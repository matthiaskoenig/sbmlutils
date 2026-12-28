"""Parse SBML and antimony into the `Model` of `sbmlutils.factory`.

`sbml_to_model` is the inverse of `create_model`. A round trip
`SBML -> sbml_to_model -> create_model -> SBML` preserves SBML core, see
https://github.com/matthiaskoenig/sbmlutils/issues/469. It reads the unit
definitions, the model units and conversionFactor, the function definitions,
compartments, species and parameters, the reactions with their species
references, modifiers and kinetic laws with local parameters, the initial
assignments, rules, events with their trigger, priority, delay and event
assignments, and constraints, and on each of these its id, name, metaid,
sboTerm, notes, annotations and fbc key-value pairs. An element without math,
which SBML allows from L3V2 on, is read without math. It also reads
`fbc:strict` of the model, its gene products and objectives with their flux
objectives, the gene product association of a reaction, as an infix string of
gene product ids, its flux bounds, the charge and chemical formula of a
species, and the user-defined constraints of the model with their components.
The parser upgrades fbc version 1 to version 2 with Rust or the reference
converter `_convert_fbc_v1`. Of `distrib` it reads the uncertainties of
every element, with their uncert parameters and spans in the order of the
document, and on each of those its type, value, variable, bounds, unit,
definitionURL, math and the uncert parameters of an external distribution, see
`_parse_uncertainties`. Of `comp` it reads the submodels of a model with their
deletions, its ports, the replaced elements and the `replacedBy` of every
element, each with the whole nested `sBaseRef` chain below it, and the model
definitions and external model definitions of the document; a model definition
is read by recursing into `_parse_model_body`, so everything of every package
inside it is read as it is for the model of the document. An external model
definition is preserved as the reference it is, `source`, `modelRef` and `md5`:
the file it names is not opened and its content is not resolved into the
document.

Models and comp model definitions retain their structured creators, creation
date and modification dates. History on other elements is reported as a loss.
The native path also reads factory-authored layouts and retains opaque
annotation XML. The reference parser reports layout loss.
Unsupported constructs include the content of the `groups`
package, an uncertainty on an element which cannot carry one and a
`<comp:replacedBy>` on an element which cannot carry one, both of which are
reported (`_drop_uncertainties`, `_drop_replaced_by`; of the elements libsbml
reads a replacement from at all, a species reference and a local parameter
are the two whose replacement is dropped), a
`<comp:replacedElement>` of an element which has neither an id nor a metaid,
which `sbmlutils.factory` has no way to name and which is reported
(`_parse_replaced_elements`), the `comp:substanceConversionFactor` libsbml
reads on a submodel although comp version 1 does not define it, and of `fbc`
the metadata of a gene product association and of the `and`, `or` and
`geneProductRef` nodes of its association, which the infix string has no place
for, and the fbc version 3 `reaction2` of a flux objective and `variable2` of
a user-defined constraint component, which the factory has no field for. The
`fbc`, `distrib` and `comp` packages a document declares are declared on the
model.
Parsed formulas expose L3 infix text and own a detached copy of the original
math tree. Only new or edited formulas need to be parsed from text on write.
"""

from __future__ import annotations

import logging
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any

from sbmlutils._libsbml import libsbml
from sbmlutils._metadata_lists import PARSED_EMPTY
from sbmlutils._native import current_session
from sbmlutils.factory import (
    AlgebraicRule,
    AssignmentRule,
    Compartment,
    Constraint,
    Creator,
    Delay,
    Deletion,
    Event,
    EventAssignment,
    ExternalModelDefinition,
    FluxObjective,
    Function,
    GeneProduct,
    InitialAssignment,
    KeyValuePair,
    KineticLaw,
    LocalParameter,
    Model,
    ModelDefinition,
    ModelUnits,
    Objective,
    Package,
    Parameter,
    Port,
    Priority,
    RateRule,
    Reaction,
    ReactionEquation,
    ReplacedBy,
    ReplacedElement,
    Sbase,
    SbaseRef,
    Species,
    Submodel,
    Trigger,
    Uncertainty,
    UncertParameter,
    UncertSpan,
    Unit,
    UnitDefinition,
    UserDefinedConstraint,
    UserDefinedConstraintComponent,
)
from sbmlutils.factory._core import _ParsedAnnotations, _ParsedFormula
from sbmlutils.factory._lists import LIST_OWNERS, OWNER_LISTS
from sbmlutils.io import antimony_to_sbml as antimony_to_sbml
from sbmlutils.io.sbml import read_sbml
from sbmlutils.metadata import BQB, BQM
from sbmlutils.metadata.miriam import BiologicalQualifierType, ModelQualifierType
from sbmlutils.native import DocumentSource, _split_source
from sbmlutils.reaction_equation import SpeciesReference
from sbmlutils.utils import all_elements
from sbmlutils.validation import (
    PreservationError,
    ValidationOptions,
    collect_construction_diagnostics,
    record_construction_diagnostic,
)

logger = logging.getLogger(__name__)


def antimony_to_model(
    source: Path | str,
    validate: bool = False,
    promote: bool = False,
    validation_options: ValidationOptions | None = None,
) -> Model:
    """Parse antimony model."""
    return sbml_to_model(
        source=antimony_to_sbml(source),
        validate=validate,
        promote=promote,
        validation_options=validation_options,
    )


# All nested model definitions share the package declarations of their
# document. Scope the flags to this parse, including recursive helper calls.
_active_packages: ContextVar[frozenset[str]] = ContextVar("sbmlutils_parser_packages")


@contextmanager
def _document_packages(doc: libsbml.SBMLDocument) -> Generator[list[Package]]:
    """Resolve package names once, independently of the XML prefix."""
    packages: list[Package] = []
    names: set[str] = set()
    for k in range(doc.getNumPlugins()):
        plugin = doc.getPlugin(k)
        name = plugin.getPackageName()
        names.add(name)
        if name == "fbc":
            version = plugin.getPackageVersion()
            packages.append(Package.FBC_V3 if version >= 3 else Package.FBC_V2)
        elif name == "comp":
            packages.append(Package.COMP_V1)
        elif name == "distrib":
            packages.append(Package.DISTRIB_V1)

    token = _active_packages.set(frozenset(names))
    try:
        yield packages
    finally:
        _active_packages.reset(token)


def _math(sbase: Any) -> str | None:
    """Get the math of an element as an SBML L3 formula string.

    Args:
        sbase: a libsbml object which has math, e.g. a rule

    Returns:
        the math as an L3 formula string, `None` if the element has no math,
        which SBML allows from L3V2 on
    """
    return _ParsedFormula(sbase.getMath()) if sbase.isSetMath() else None


def _parse_sbase_kwargs(sbase: libsbml.SBase) -> dict[str, Any]:
    """Parse SBase information in dictionary.

    Args:
        sbase: the libsbml.SBase to parse

    Returns:
        the kwargs accepted by `Sbase.__init__`
    """
    # Keep the SBO attribute separate from explicit CVTerms (issue 469).
    count = sbase.getNumCVTerms()
    annotations: list[tuple[BQB | BQM, str]] = [] if count else PARSED_EMPTY
    for i in range(count):
        cv = sbase.getCVTerm(i)
        kind = cv.getQualifierType()
        qualifier: BQB | BQM
        if kind == libsbml.MODEL_QUALIFIER:
            qualifier = BQM[ModelQualifierType[cv.getModelQualifierType()][4:]]
        elif kind == libsbml.BIOLOGICAL_QUALIFIER:
            qualifier = BQB[
                BiologicalQualifierType[cv.getBiologicalQualifierType()][4:]
            ]
        else:
            raise ValueError(f"Unsupported qualifier type: '{kind}'")
        annotations.extend(
            (qualifier, cv.getResourceURI(j)) for j in range(cv.getNumResources())
        )

    kwargs: dict[str, Any] = {
        "sid": sbase.getId() if sbase.isSetId() else None,
        "name": sbase.getName() if sbase.isSetName() else None,
        "metaId": sbase.getMetaId() if sbase.isSetMetaId() else None,
        "sboTerm": sbase.getSBOTermID() if sbase.isSetSBOTerm() else None,
        "annotations": annotations,
    }

    # keyValuePairs
    packages = _active_packages.get()
    sbase_fbc = sbase.getPlugin("fbc") if "fbc" in packages else None
    kvps: list[KeyValuePair] = PARSED_EMPTY
    if sbase_fbc and sbase_fbc.getNumKeyValuePairs():
        kvps = []
        kvp: libsbml.KeyValuePair
        for kvp in sbase_fbc.getListOfKeyValuePairs():
            kvp_kwargs = _drop_unwritable(_parse_sbase_kwargs(kvp), kvp)
            # libsbml writes no nested `<fbc:listOfKeyValuePairs>` inside a
            # `<fbc:keyValuePair>` and reads none, so a `KeyValuePair` does
            # not offer `keyValuePairs`; the list read here is always empty
            kvp_kwargs.pop("keyValuePairs")
            kvps.append(
                KeyValuePair(
                    key=kvp.getKey(),
                    value=kvp.getValue(),
                    uri=kvp.getUri() if kvp.isSetUri() else None,
                    **kvp_kwargs,
                )
            )

    kwargs["keyValuePairs"] = kvps
    # notes are the xhtml of the source document; `Sbase._process_notes`
    # detects that and stores them verbatim instead of rendering them
    if sbase.isSetNotes():
        kwargs["notes"] = sbase.getNotesString()

    # These groups can belong to unnamed elements, even to another list.
    # Read them on the owner instead of resolving them by SId later.
    kwargs["uncertainties"] = PARSED_EMPTY
    kwargs["replacedBy"] = None
    if "distrib" in packages or "comp" in packages:
        groups: list[libsbml.ListOf] = []
        if "distrib" in packages:
            distrib = sbase.getPlugin("distrib")
            if (
                isinstance(distrib, libsbml.DistribSBasePlugin)
                and distrib.getNumUncertainties()
            ):
                groups.append(distrib.getListOfUncertainties())
                kwargs["uncertainties"] = _parse_uncertainties(distrib)
            if (
                isinstance(sbase, libsbml.UncertParameter)
                and sbase.getNumUncertParameters()
            ):
                groups.append(sbase.getListOfUncertParameters())
        if "comp" in packages:
            comp = sbase.getPlugin("comp")
            if isinstance(comp, libsbml.CompSBasePlugin):
                if comp.getNumReplacedElements():
                    groups.append(comp.getListOfReplacedElements())
                if comp.isSetReplacedBy():
                    kwargs["replacedBy"] = _parse_replaced_by(
                        sbase, comp.getReplacedBy()
                    )
        if fields := {
            f"{group.getPackageName()}:{group.getElementName()}": _list_sbase(group)
            for group in groups
            if _has_list_fields(group)
        }:
            carried = _ParsedAnnotations(lists=fields)
            carried.extend(annotations)
            kwargs["annotations"] = carried

    return kwargs


def _drop_uncertainties(kwargs: dict[str, Any], sbase: libsbml.SBase) -> dict[str, Any]:
    """Drop the uncertainties of an element which cannot carry them, loudly.

    Every SBML element can carry uncertainties and libsbml reads them from
    every element, but not every element of `sbmlutils.factory` can write them
    back: a `Model`, a `UnitDefinition`, a species reference (`SpeciesReference`),
    a `KeyValuePair`, an `Uncertainty` and the children of one have no
    `uncertainties` field at all. Passing them on would lose them silently in
    the writer, so they are dropped here, where the element is known and the
    loss can be reported. No document of the corpus carries one, see
    https://github.com/matthiaskoenig/sbmlutils/issues/469.

    Args:
        kwargs: the kwargs of the element, as `_parse_sbase_kwargs` built them
        sbase: the libsbml element they were parsed from

    Returns:
        the kwargs without `uncertainties`
    """
    uncertainties: list[Uncertainty] = kwargs.pop("uncertainties", PARSED_EMPTY)
    if uncertainties:
        annotations = kwargs.get("annotations")
        if isinstance(annotations, _ParsedAnnotations) and annotations.lists:
            annotations.lists.pop("distrib:listOfUncertainties", None)
        _record_preservation_loss(
            "unsupported_uncertainties",
            "The factory cannot carry uncertainties on this element.",
            sbase,
            count=len(uncertainties),
        )
        logger.error(
            "The %s uncertainties of the %s '%s' are lost: the element of "
            "sbmlutils cannot carry them.",
            len(uncertainties),
            sbase.getElementName(),
            sbase.getId() if sbase.isSetId() else "",
        )
    return kwargs


def _drop_replaced_by(kwargs: dict[str, Any], sbase: libsbml.SBase) -> dict[str, Any]:
    """Drop the comp replacedBy of an element which cannot carry one, loudly.

    comp allows a `<comp:replacedBy>` on every SBML element, but libsbml only
    reads one from an element it attaches a `CompSBasePlugin` to, and not
    every element of `sbmlutils.factory` can write one back. Three groups
    do not offer the field:

    - a `Model`, a species reference (`SpeciesReference`), an `UncertParameter`,
      an `UncertSpan` and the comp references themselves (`Port`,
      `ReplacedElement`, `ReplacedBy`, `Deletion`, `SbaseRef`, `Submodel`,
      `ExternalModelDefinition`) have no `replacedBy` field at all,
    - a `Priority`, a `GeneProduct`, an `Objective`, a `FluxObjective`, a
      `UserDefinedConstraint`, a `UserDefinedConstraintComponent`, an
      `Uncertainty` and a `KeyValuePair` do not offer one because libsbml
      attaches no `CompSBasePlugin` to the element they create, so it can
      neither write nor read a replacement there,
    - a `LocalParameter` does not offer one because no `<comp:replacedBy>` on
      a `<localParameter>` is valid, see the class docstring.

    Passing it on would raise a `TypeError` in the constructor, so it is
    dropped here, where the element is known and the loss can be reported.
    For the second group there is nothing to report: libsbml reads no
    replacement from those elements, so the value popped here is always
    `None`. No document of the corpus carries one on any of these elements:
    the 31 replacements of the corpus sit on a species, a compartment, a
    parameter or a reaction, see
    https://github.com/matthiaskoenig/sbmlutils/issues/469.

    Args:
        kwargs: the kwargs of the element, as `_parse_sbase_kwargs` built them
        sbase: the libsbml element they were parsed from

    Returns:
        the kwargs without `replacedBy`
    """
    replaced_by: ReplacedBy | None = kwargs.pop("replacedBy", None)
    if replaced_by is not None:
        _record_preservation_loss(
            "unsupported_replaced_by",
            "The factory cannot carry replacedBy on this element.",
            sbase,
            count=1,
        )
        logger.error(
            "The replacedBy of the %s '%s' is lost: the element of sbmlutils "
            "cannot carry one.",
            sbase.getElementName(),
            sbase.getId() if sbase.isSetId() else "",
        )
    return kwargs


def _drop_unwritable(kwargs: dict[str, Any], sbase: libsbml.SBase) -> dict[str, Any]:
    """Drop both fields of an element which can write back neither of them.

    `_parse_sbase_kwargs` reads the distrib uncertainties and the comp
    replacedBy of every element, and most elements which cannot write one of
    them back cannot write the other either, so the two drops are applied
    together here. `_drop_uncertainties` and `_drop_replaced_by` say which
    elements those are and why; they are used on their own for the elements
    which can write one but not the other, a `UnitDefinition`, which carries
    a replacedBy and no uncertainties, and a `LocalParameter`, a `Priority`
    and the fbc elements, which carry uncertainties and no replacedBy.

    Args:
        kwargs: the kwargs of the element, as `_parse_sbase_kwargs` built them
        sbase: the libsbml element they were parsed from

    Returns:
        the kwargs without `uncertainties` and without `replacedBy`
    """
    return _drop_replaced_by(_drop_uncertainties(kwargs, sbase), sbase)


def _element_ref(sbase: libsbml.SBase) -> str:
    """Name an element the way the `elementRef` of a comp replacement names it.

    `ReplacedElement.elementRef` and `ReplacedBy.elementRef` both hold the
    element a replacement belongs to, so both are read the same way here: the
    id of the element, its metaid where it has no id, which a rule, an initial
    assignment, an event assignment and a kinetic law below SBML L3V2 do not,
    and the empty string for an element which has neither.

    Args:
        sbase: the libsbml element a replacement sits on, whose document is
            held by the caller

    Returns:
        the id, the metaid, or the empty string
    """
    if sbase.isSetIdAttribute():
        element_id: str = sbase.getIdAttribute()
        return element_id
    if sbase.isSetMetaId():
        meta_id: str = sbase.getMetaId()
        return meta_id
    return ""


def _parse_replaced_by(
    sbase: libsbml.SBase, replaced_by: libsbml.ReplacedBy
) -> ReplacedBy:
    """Parse the `<comp:replacedBy>` of an element.

    comp puts the replacement of an element on the element itself, which is
    where `Sbase.replacedBy` holds it and `Sbase.create_replaced_by` writes it
    back from, so the element it belongs to is the element it is read on.

    Args:
        sbase: the libsbml element, whose document is held by the caller
        replaced_by: the replacement attached to this element

    Returns:
        the `ReplacedBy` of the element
    """
    return ReplacedBy(
        # the element the replacement sits on. `ReplacedBy.create_sbml` is
        # handed that element rather than resolving this, so an element which
        # `_element_ref` cannot name is written all the same
        elementRef=_element_ref(sbase),
        # `comp:submodelRef` is required; `getSubmodelRef` answers the empty
        # string for a document which states none, which the writer passes to
        # libsbml, which leaves the attribute unset again
        submodelRef=replaced_by.getSubmodelRef(),
        **_parse_sbase_ref_kwargs(replaced_by),
    )


def _replaced_element_ref(
    model: libsbml.Model, element: libsbml.SBase, count: int
) -> str | None:
    """Name the element of a replaced element, or report why it cannot be named.

    `ReplacedElement.create_sbml` resolves `elementRef` against the model it
    writes into, in this order: the id of an element, the id of a unit
    definition, which lives in a namespace of its own, and the metaid of an
    element. Two elements cannot be named in it, and each is a loss which is
    reported here rather than left to the writer:

    - an element which has neither an id nor a metaid, which SBML allows of a
      rule, an initial assignment, an event assignment and a kinetic law,
    - an element whose metaid is the id of another element or of a unit
      definition of the same model, since the writer resolves both before it
      tries a metaid and would put the replacement into that other element,
      silently and wrongly.

    Neither occurs in the corpus: of its 343 replaced elements 341 sit on an
    element with an id and 2 on a rate rule whose metaid names nothing else,
    see https://github.com/matthiaskoenig/sbmlutils/issues/469.

    Args:
        model: the libsbml.Model, or libsbml.ModelDefinition, the replacement
            is read from and will be written into. It is the model passed
            down, never `element.getModel()`, which answers with the model of
            the document for an element inside a `<comp:modelDefinition>`
        element: the libsbml element the replacements sit on
        count: how many replaced elements sit on it, which the report names,
            since every one of them is lost together

    Returns:
        the `elementRef` of the replacements, `None` if the element has no
        unambiguous one, in which case the loss was reported
    """
    element_ref: str = _element_ref(element)
    if not element_ref:
        _record_preservation_loss(
            "unnamed_replacement",
            "A replacedElement owner has neither an id nor a metaid.",
            element,
            count=count,
        )
        logger.error(
            "The %s replacedElement(s) of a %s are lost: sbmlutils names the "
            "element of a replacedElement by its id or its metaid, and this "
            "element has neither.",
            count,
            element.getElementName(),
        )
        return None
    if element.isSetIdAttribute():
        return element_ref
    shadowing: libsbml.SBase | None = model.getElementBySId(
        element_ref
    ) or model.getUnitDefinition(element_ref)
    if shadowing is not None:
        _record_preservation_loss(
            "ambiguous_replacement",
            "A replacement owner metaid shadows an existing symbol.",
            element,
            count=count,
        )
        logger.error(
            "The %s replacedElement(s) of the %s with the metaid '%s' are "
            "lost: sbmlutils names an element without an id by its metaid, "
            "and this metaid is the id of the %s of the same model, which the "
            "replacement would be written into instead.",
            count,
            element.getElementName(),
            element_ref,
            shadowing.getElementName(),
        )
        return None
    return element_ref


def _parse_replaced_elements(model: libsbml.Model, m: Model) -> None:
    """Parse the comp replaced elements of the elements of a model.

    comp puts a `<comp:replacedElement>` on the element it replaces and
    libsbml reads it from the comp plugin of that element.
    `sbmlutils.factory` holds them in the `replaced_elements` of the model
    instead, each naming its element in `elementRef`, see
    `_replaced_element_ref` for how that name is found and for the two
    elements which cannot be named in it.

    The model itself is not walked: `getListOfAllElements` yields the elements
    of a model and not the model, and `ReplacedElement.create_sbml` resolves
    an `elementRef` against the elements of the model, never the model itself.
    No document of the corpus puts a replaced element on a model.

    Args:
        model: the libsbml.Model, or libsbml.ModelDefinition, to read
        m: the `Model` to populate
    """
    element: libsbml.SBase
    for element in all_elements(model):
        comp: libsbml.SBasePlugin | None = element.getPlugin("comp")
        if not isinstance(comp, libsbml.CompSBasePlugin):
            continue
        # counted rather than iterated: libsbml creates the
        # `<comp:listOfReplacedElements>` only when its first element is
        # added and answers `getListOfReplacedElements()` with `None` for an
        # element which has none, measured with libsbml 5.21.2, which
        # `tests/structural.py` handles the same way in `_items`
        count: int = comp.getNumReplacedElements()
        if not count:
            continue
        # the name of the element is the same for every replacement on it, so
        # it is looked up, and a loss reported, once per element
        element_ref: str | None = _replaced_element_ref(model, element, count)
        if element_ref is None:
            continue
        for k in range(count):
            replaced: libsbml.ReplacedElement = comp.getReplacedElement(k)
            m.replaced_elements.append(
                ReplacedElement(
                    elementRef=element_ref,
                    unit_owner=isinstance(element, libsbml.UnitDefinition),
                    # required, see `_parse_replaced_by` on the empty string
                    submodelRef=replaced.getSubmodelRef(),
                    deletion=(
                        replaced.getDeletion() if replaced.isSetDeletion() else None
                    ),
                    conversionFactor=(
                        replaced.getConversionFactor()
                        if replaced.isSetConversionFactor()
                        else None
                    ),
                    **_parse_sbase_ref_kwargs(replaced),
                )
            )


def _parse_sbase_ref_kwargs(ref: libsbml.SBaseRef) -> dict[str, Any]:
    """Parse the references and the metadata of a comp `SBaseRef`.

    These are the kwargs `SbaseRef.__init__` takes and every subclass of it
    passes on: the four references by which comp names an element, the nested
    `<comp:sBaseRef>` chain and the `Sbase` fields. None of the subclasses
    offers `uncertainties` or `replacedBy`, so both are dropped, loudly, see
    `_drop_unwritable`.

    Args:
        ref: the libsbml.Port, ReplacedElement, ReplacedBy, Deletion or
            SBaseRef to parse; its document is held by the caller

    Returns:
        the kwargs accepted by `SbaseRef.__init__`
    """
    return {
        "portRef": ref.getPortRef() if ref.isSetPortRef() else None,
        "idRef": ref.getIdRef() if ref.isSetIdRef() else None,
        "unitRef": ref.getUnitRef() if ref.isSetUnitRef() else None,
        "metaIdRef": ref.getMetaIdRef() if ref.isSetMetaIdRef() else None,
        "sBaseRef": _parse_nested_sbase_ref(ref),
        **_drop_unwritable(_parse_sbase_kwargs(ref), ref),
    }


def _parse_nested_sbase_ref(ref: libsbml.SBaseRef) -> SbaseRef | None:
    """Parse the nested `<comp:sBaseRef>` chain of a comp reference.

    A port, a deletion, a replaced element, a replaced by and an `sBaseRef`
    itself can hold one `<comp:sBaseRef>` child, which continues the reference
    into a submodel of the element referenced, to arbitrary depth. Every level
    is a plain `SbaseRef`: a nested level is written as a `<comp:sBaseRef>`
    whatever it references from, and it carries none of the attributes which
    make a level a port, a deletion or a replacement.

    Args:
        ref: the libsbml comp reference whose chain is read; its document is
            held by the caller

    Returns:
        the next level of the chain, with the rest of the chain below it,
        `None` for a reference which ends here
    """
    if not ref.isSetSBaseRef():
        return None
    nested: libsbml.SBaseRef = ref.getSBaseRef()
    return SbaseRef(**_parse_sbase_ref_kwargs(nested))


def _parse_uncertainties(distrib: libsbml.DistribSBasePlugin) -> list[Uncertainty]:
    """Parse the distrib uncertainties of an element.

    Args:
        distrib: the distrib plugin on the element

    Returns:
        the uncertainties of the element, in document order
    """
    uncertainties: list[Uncertainty] = [
        Uncertainty(
            uncertParameters=[
                _parse_uncert_child(child)
                for child in uncertainty.getListOfUncertParameters()
            ],
            **_drop_unwritable(_parse_sbase_kwargs(uncertainty), uncertainty),
        )
        for uncertainty in distrib.getListOfUncertainties()
    ]
    return uncertainties


def _parse_uncert_child(
    child: libsbml.UncertParameter,
) -> UncertParameter | UncertSpan:
    """Parse one element of a `distrib:listOfUncertParameters`.

    The list holds `distrib:uncertParameter` and `distrib:uncertSpan`
    elements in one order, and libsbml reads a span as the `UncertSpan`
    subclass of `UncertParameter` in the same list: there is no getter of its
    own for it, so the class of the object read is what tells the two apart.

    An element which states no `distrib:type` is read with `type=None` and
    written without one: SBML requires the attribute, libsbml reads and writes
    an element without it, and a round trip must not invent a type nor drop
    the element.

    Args:
        child: the libsbml.UncertParameter, which is a libsbml.UncertSpan for
            a span; its document is held by the caller

    Returns:
        the `UncertSpan` of a span, the `UncertParameter` of a parameter, with
        the uncert parameters of its own
    """
    kwargs: dict[str, Any] = {
        "type": child.getType() if child.isSetType() else None,
        "unit": child.getUnits() if child.isSetUnits() else None,
        "definitionURL": (
            child.getDefinitionURL() if child.isSetDefinitionURL() else None
        ),
        "math": _math(child),
        # the parameters of an external distribution, which SBML nests in an
        # uncert parameter
        "uncertParameters": [
            _parse_uncert_child(nested) for nested in child.getListOfUncertParameters()
        ],
        **_drop_unwritable(_parse_sbase_kwargs(child), child),
    }
    if isinstance(child, libsbml.UncertSpan):
        return UncertSpan(
            valueLower=child.getValueLower() if child.isSetValueLower() else None,
            varLower=child.getVarLower() if child.isSetVarLower() else None,
            valueUpper=child.getValueUpper() if child.isSetValueUpper() else None,
            varUpper=child.getVarUpper() if child.isSetVarUpper() else None,
            **kwargs,
        )
    return UncertParameter(
        value=child.getValue() if child.isSetValue() else None,
        var=child.getVar() if child.isSetVar() else None,
        **kwargs,
    )


def _parse_factor(unit: libsbml.Unit) -> Unit:
    """Read the real exponent and retain any fields attached to this factor."""
    fields = _parse_sbase_kwargs(unit)
    return Unit(
        kind=libsbml.UnitKind_toString(unit.getKind()),
        exponent=unit.getExponentAsDouble() if unit.isSetExponent() else 1.0,
        scale=unit.getScale() if unit.isSetScale() else 0,
        multiplier=unit.getMultiplier() if unit.isSetMultiplier() else 1.0,
        metadata=Sbase(**fields) if any(fields.values()) else None,
    )


def _parse_udef_kwargs(sbase: libsbml.SBase) -> dict[str, Any]:
    """Parse SBase information of a UnitDefinition.

    A UnitDefinition has no uncertainties, so that key is removed.

    Args:
        sbase: the libsbml.UnitDefinition to parse

    Returns:
        the kwargs accepted by `UnitDefinition.__init__`
    """
    return _drop_uncertainties(_parse_sbase_kwargs(sbase), sbase)


def _parse_variable_kwargs(sbase: libsbml.SBase) -> dict[str, Any]:
    """Parse SBase information of a Rule, InitialAssignment or similar.

    libsbml aliases `getId`/`isSetId` to the `variable`/`symbol` attribute
    on rules and initial assignments, and to the `variable` attribute on
    an event assignment, so `_parse_sbase_kwargs`'s `sid` is not the real
    id: it reports the variable name whether or not the source XML
    actually carried an id attribute. Passing it through would resurrect
    it as a real, separately-declared SId on the round trip, which then
    collides with the variable's own element (a compartment, species or
    parameter of that same id). `isSetIdAttribute` is the accessor which
    reflects the actual L3 core `id` attribute.

    Args:
        sbase: the libsbml Rule, InitialAssignment, AlgebraicRule or
            EventAssignment to parse

    Returns:
        the kwargs accepted by the corresponding `Sbase` subclass, with
        `sid` set from the real id attribute, `None` if the source did
        not set one. `sid` is a required key even when its value is
        `None`: `AlgebraicRule.__init__` takes it as a required
        parameter, so it must not be popped from the kwargs.
    """
    kwargs = _parse_sbase_kwargs(sbase)
    kwargs["sid"] = sbase.getIdAttribute() if sbase.isSetIdAttribute() else None
    return kwargs


def _charge(species_fbc: libsbml.FbcSpeciesPlugin | None) -> float | None:
    """Get the fbc charge of a species.

    libsbml keeps the integer charge of fbc version 2 and the double charge of
    fbc version 3 apart: it reads and writes only the one of the version of
    the document, and the getter of the other one returns 0. The charge is
    therefore read through the accessor of the version of the plugin, and as
    the `float` of `Species.charge`; which of the two libsbml is given back is
    the decision of `Species._set_charge`, from the fbc version of the
    document it writes into.

    Args:
        species_fbc: the fbc plugin of a species, `None` for a document
            without fbc

    Returns:
        the charge, `None` if the species has none
    """
    if species_fbc is None or not species_fbc.isSetCharge():
        return None
    if species_fbc.getPackageVersion() >= 3:
        charge_double: float = species_fbc.getChargeAsDouble()
        return charge_double
    charge: int = species_fbc.getCharge()
    return float(charge)


def _objective_type(objective: libsbml.Objective) -> str:
    """Get the type of an objective, `maximize` for a document which has none.

    `fbc:type` is required on an objective, so a document without it is
    invalid, and `Objective` has no field for a missing one:
    `Objective.normalize_objective_type` refuses `None` as well as the empty
    string `getType()` returns for an unset attribute. Reading what is there
    is what a parser does, so such an objective is read with the `maximize` of
    the `Objective` default and the problem is logged.

    Args:
        objective: the libsbml.Objective to read

    Returns:
        the type of the objective, `"maximize"` if it has none
    """
    if objective.isSetType():
        objective_type: str = objective.getType()
        return objective_type
    _record_preservation_loss(
        "defaulted_objective_type",
        "An absent objective type is replaced with maximize.",
        objective,
    )
    logger.error(
        "Objective '%s' has no 'fbc:type', which fbc requires of every "
        "objective; it is read as 'maximize'.",
        objective.getIdAttribute(),
    )
    return "maximize"


def _variable_type(
    sbase: libsbml.FluxObjective | libsbml.UserDefinedConstraintComponent,
) -> str | None:
    """Get the fbc variableType of a flux objective or a constraint component.

    `variableType` was added in fbc version 3, so it is unset on every fbc
    version 2 document, and an fbc version 3 document which omits it is
    invalid. Either way the element states none, which `FluxObjective` and
    `UserDefinedConstraintComponent` hold as `None` and write as an absent
    attribute: an element read without a variable type is written without one
    rather than being given the `"linear"` the fbc version 3 default implies.

    Args:
        sbase: the flux objective or constraint component to read

    Returns:
        the name of the variable type, `None` if the element has none
    """
    if not sbase.isSetVariableType():
        return None
    variable_type: str = sbase.getVariableTypeAsString()
    return variable_type


def _gene_product_association(
    reaction_fbc: libsbml.FbcReactionPlugin | None,
) -> str | None:
    """Get the gene product association of a reaction as an infix string of ids.

    `Reaction.geneProductAssociation` holds the association as an infix string
    which `Reaction.create_sbml` writes with `setAssociation(infix,
    usingId=True, addMissingGP=False)`, so the string has to name the gene
    products by their id. `FbcAssociation.toInfix(usingId=True)` is the
    accessor of that side; `toInfix()` writes the labels, which are the gene
    names and neither unique nor resolvable as an id.

    Args:
        reaction_fbc: the fbc plugin of a reaction, `None` for a document
            without fbc

    Returns:
        the association as an infix string of gene product ids, `None` if the
        reaction has no association, or one without an `and`, `or` or
        `geneProductRef` child
    """
    if reaction_fbc is None or not reaction_fbc.isSetGeneProductAssociation():
        return None
    gpa: libsbml.GeneProductAssociation = reaction_fbc.getGeneProductAssociation()
    if not gpa.isSetAssociation():
        return None
    association: libsbml.FbcAssociation = gpa.getAssociation()
    infix: str = association.toInfix(True)
    return infix


def _parse_fbc_model(model_fbc: libsbml.FbcModelPlugin, m: Model) -> None:
    """Parse the fbc content of a model itself into an already constructed `Model`.

    This is what the fbc plugin of a model carries: `fbc:strict`, the gene
    products, the objectives with their flux objectives and which of them is
    active, and the user-defined constraints of fbc version 3 with their
    components. The fbc content of a species, of a reaction and of any element
    with key-value pairs belongs to those elements and is read where they are.

    Args:
        model_fbc: the fbc plugin of a libsbml.Model or libsbml.ModelDefinition
        m: the `Model` to populate
    """
    # `fbc:strict`. A model which does not state it leaves `m.strict` at
    # `None`, which is written as `fbc:strict="false"`, the weakest claim:
    # that is the case for a document which declared fbc version 1, whose
    # `strict` `_convert_fbc_v1` unsets again, since claiming `true` for a
    # model which never said so makes every `constant="false"` species
    # reference of it an error (libsbml 2020714).
    if model_fbc.isSetStrict():
        m.strict = model_fbc.getStrict()

    # the gene products, which the associations of the reactions reference by
    # id; `Model._create_sbml` creates them before the reactions, so that
    # `Reaction.geneProductAssociation` resolves every id it names
    gene_product: libsbml.GeneProduct
    for gene_product in model_fbc.getListOfGeneProducts():
        m.gene_products.append(
            GeneProduct(
                label=gene_product.getLabel(),
                associatedSpecies=(
                    gene_product.getAssociatedSpecies()
                    if gene_product.isSetAssociatedSpecies()
                    else None
                ),
                **_drop_replaced_by(_parse_sbase_kwargs(gene_product), gene_product),
            )
        )

    # fbc objectives; `active` is not an attribute of an objective, it is
    # the `activeObjective` of the list, which names at most one of them
    objectives: libsbml.ListOfObjectives = model_fbc.getListOfObjectives()
    active: str | None = (
        objectives.getActiveObjective() if objectives.isSetActiveObjective() else None
    )
    objective: libsbml.Objective
    for objective in objectives:
        flux_objectives: list[FluxObjective] = [
            FluxObjective(
                reaction=flux_objective.getReaction(),
                coefficient=flux_objective.getCoefficient(),
                variableType=_variable_type(flux_objective),
                **_drop_replaced_by(
                    _parse_sbase_kwargs(flux_objective), flux_objective
                ),
            )
            for flux_objective in objective.getListOfFluxObjectives()
        ]
        m.objectives.append(
            Objective(
                objectiveType=_objective_type(objective),
                active=objective.getIdAttribute() == active,
                fluxObjectives=flux_objectives,
                # every flux objective carries the variableType of the
                # document, so none of them is to be given the authoring
                # default of the objective
                variableType=None,
                **_drop_replaced_by(_parse_sbase_kwargs(objective), objective),
            )
        )

    # fbc user-defined constraints, added in fbc version 3
    constraint_fbc: libsbml.UserDefinedConstraint
    for constraint_fbc in model_fbc.getListOfUserDefinedConstraints():
        components: list[UserDefinedConstraintComponent] = [
            UserDefinedConstraintComponent(
                coefficient=component.getCoefficient(),
                variable=component.getVariable(),
                variableType=_variable_type(component),
                **_drop_replaced_by(_parse_sbase_kwargs(component), component),
            )
            for component in constraint_fbc.getListOfUserDefinedConstraintComponents()
        ]
        m.user_defined_constraints.append(
            UserDefinedConstraint(
                lowerBound=constraint_fbc.getLowerBound(),
                upperBound=constraint_fbc.getUpperBound(),
                components=components,
                # as above, every component carries its own
                variableType=None,
                **_drop_replaced_by(
                    _parse_sbase_kwargs(constraint_fbc), constraint_fbc
                ),
            )
        )


def _parse_comp_model(model_comp: libsbml.CompModelPlugin, m: Model) -> None:
    """Parse the comp content of a model itself into an already constructed `Model`.

    This is what the comp plugin of a model carries: its submodels, with the
    deletions of each, and its ports. A model definition holds submodels and
    ports of its own, and it is a `libsbml.Model` like any other, so the
    recursion of `_parse_model_body` reads them with this function too.

    The replaced elements and the `<comp:replacedBy>` of an element belong to
    that element rather than to the model and are read where it is, see
    `_parse_replaced_elements` and `_parse_replaced_by`; the model definitions
    and external model definitions of a document are children of its `<sbml>`
    element and are read by `_parse_comp_document`.

    Args:
        model_comp: the comp plugin of a libsbml.Model or libsbml.ModelDefinition
        m: the `Model` to populate
    """
    submodel: libsbml.Submodel
    for submodel in model_comp.getListOfSubmodels():
        m.submodels.append(
            Submodel(
                # `comp:modelRef` is required on a submodel; a submodel which
                # states none is read without one and reported by
                # `Submodel.create_sbml` when the document is written
                modelRef=(submodel.getModelRef() if submodel.isSetModelRef() else None),
                timeConversionFactor=(
                    submodel.getTimeConversionFactor()
                    if submodel.isSetTimeConversionFactor()
                    else None
                ),
                extentConversionFactor=(
                    submodel.getExtentConversionFactor()
                    if submodel.isSetExtentConversionFactor()
                    else None
                ),
                **_drop_unwritable(_parse_sbase_kwargs(submodel), submodel),
            )
        )

        # SBML puts a deletion under the submodel it deletes from;
        # `Model.deletions` holds it with the id of that submodel instead,
        # which `Deletion.create_sbml` puts it back under
        deletion: libsbml.Deletion
        for deletion in submodel.getListOfDeletions():
            m.deletions.append(
                Deletion(
                    submodelRef=submodel.getId(),
                    **_parse_sbase_ref_kwargs(deletion),
                )
            )

    # a port is read into the `ports` of the model, which is the one of the
    # two ways `sbmlutils.factory` writes a port that keeps the port's own id,
    # name, metaId, sboTerm, notes and annotations and its position in the
    # `<comp:listOfPorts>`. The `port=` shorthand of an element is the other
    # one; it is not used here, so no port is written twice, and it is not
    # offered by every element a port can reference anyway.
    port: libsbml.Port
    for port in model_comp.getListOfPorts():
        m.ports.append(
            Port(
                # the port states its sboTerm or it has none: `Port.create_sbml`
                # invents the SBO term of the port type for a port which
                # states neither, which is an authoring convenience and not
                # what a document said
                portType=None,
                **_parse_sbase_ref_kwargs(port),
            )
        )


def _parse_history(model: libsbml.Model, m: Model) -> None:
    """Detach structured creators and timestamps from their native owner."""
    history = model.getModelHistory()
    if not history.getNumCreators():
        _record_preservation_loss(
            "model_history",
            "A history without creators cannot be written by libSBML.",
            model,
        )
        return
    for index in range(history.getNumCreators()):
        creator = history.getCreator(index)
        if creator.isSetName():
            _record_preservation_loss(
                "model_history",
                "An unstructured creator name cannot be preserved as separate names.",
                model,
            )
        m.creators.append(
            Creator(
                familyName=creator.getFamilyName(),
                givenName=creator.getGivenName(),
                email=creator.getEmail(),
                organization=creator.getOrganization(),
            )
        )
    if history.isSetCreatedDate():
        m.created = history.getCreatedDate().getDateAsString()
    # Explicitly empty means no recorded dates. The None default would
    # otherwise timestamp a creator-only history on every write.
    m.modified = [
        history.getModifiedDate(i).getDateAsString()
        for i in range(history.getNumModifiedDates())
    ]


def _parse_model_body(model: libsbml.Model, m: Model) -> None:
    """Parse the body of a model into an already constructed `Model`.

    Populates `m` with everything `sbml_to_model` parses from `model`: unit
    definitions, model units, function definitions, compartments, species,
    parameters, reactions with kinetic laws, initial assignments, rules,
    events and constraints, with the gene product association and the flux
    bounds of a reaction and the charge and chemical formula of a species, the
    fbc content of the model itself, see `_parse_fbc_model`, and its comp
    content, see `_parse_comp_model` and `_parse_replaced_elements`. `model`
    can be any `libsbml.Model`, including a `libsbml.ModelDefinition`, which
    subclasses it, which is how `_parse_comp_document` reads a model
    definition with this same parser.

    Args:
        model: the libsbml.Model, or libsbml.ModelDefinition, to parse
        m: the `Model` to populate; already constructed, with its own
            `Sbase` fields set. `packages` is the only field of a model which
            is not parsed here, since a package is declared on the `<sbml>`
            element of the document and not on a model, see `sbml_to_model`
    """
    packages = _active_packages.get()
    # a parsed model carries whatever the source file had, so the authoring
    # hints of `Sbase._set_fields` are noise when it is written back out
    m.parsed = True

    if model.isSetModelHistory():
        _parse_history(model, m)

    # conversion factor
    m.conversionFactor = (
        model.getConversionFactor() if model.isSetConversionFactor() else None
    )

    # unit definitions
    udef: libsbml.UnitDefinition
    for udef in model.getListOfUnitDefinitions():
        units = [_parse_factor(u) for u in udef.getListOfUnits()]
        m.units.append(UnitDefinition(units=units, **_parse_udef_kwargs(udef)))

    # model units
    m.model_units = ModelUnits(
        time=model.getTimeUnits() if model.isSetTimeUnits() else None,
        extent=model.getExtentUnits() if model.isSetExtentUnits() else None,
        substance=model.getSubstanceUnits() if model.isSetSubstanceUnits() else None,
        length=model.getLengthUnits() if model.isSetLengthUnits() else None,
        area=model.getAreaUnits() if model.isSetAreaUnits() else None,
        volume=model.getVolumeUnits() if model.isSetVolumeUnits() else None,
    )

    # function definitions
    fd: libsbml.FunctionDefinition
    for fd in model.getListOfFunctionDefinitions():
        m.functions.append(Function(value=_math(fd), **_parse_sbase_kwargs(fd)))

    p: libsbml.Parameter
    for p in model.getListOfParameters():
        d = _parse_sbase_kwargs(p)
        m.parameters.append(
            Parameter(
                value=p.getValue() if p.isSetValue() else None,
                unit=p.getUnits() if p.isSetUnits() else None,
                constant=p.getConstant() if p.isSetConstant() else True,
                **d,
            )
        )

    c: libsbml.Compartment
    for c in model.getListOfCompartments():
        m.compartments.append(
            Compartment(
                value=c.getSize() if c.isSetSize() else None,
                constant=c.getConstant() if c.isSetConstant() else True,
                # SBML declares spatialDimensions a double from L3 on, and
                # `getSpatialDimensions` is the accessor of the unsigned
                # integer attribute of L2, which returns 0 for a value which
                # is not integral, e.g. the 2.7 of test suite case 01310
                spatialDimensions=(
                    c.getSpatialDimensionsAsDouble()
                    if c.isSetSpatialDimensions()
                    else None
                ),
                unit=c.getUnits() if c.isSetUnits() else None,
                **_parse_sbase_kwargs(c),
            )
        )

    s: libsbml.Species
    for s in model.getListOfSpecies():
        species_fbc: libsbml.FbcSpeciesPlugin | None = (
            s.getPlugin("fbc") if "fbc" in packages else None
        )
        m.species.append(
            Species(
                charge=_charge(species_fbc),
                chemicalFormula=(
                    species_fbc.getChemicalFormula()
                    if species_fbc is not None and species_fbc.isSetChemicalFormula()
                    else None
                ),
                compartment=s.getCompartment(),
                initialAmount=s.getInitialAmount() if s.isSetInitialAmount() else None,
                initialConcentration=(
                    s.getInitialConcentration()
                    if s.isSetInitialConcentration()
                    else None
                ),
                constant=s.getConstant() if s.isSetConstant() else False,
                hasOnlySubstanceUnits=(
                    s.getHasOnlySubstanceUnits()
                    if s.isSetHasOnlySubstanceUnits()
                    else False
                ),
                boundaryCondition=(
                    s.getBoundaryCondition() if s.isSetBoundaryCondition() else False
                ),
                substanceUnit=(
                    s.getSubstanceUnits() if s.isSetSubstanceUnits() else None
                ),
                conversionFactor=(
                    s.getConversionFactor() if s.isSetConversionFactor() else None
                ),
                **_parse_sbase_kwargs(s),
            )
        )

    # reactions
    r: libsbml.Reaction
    formula: str | None

    for r in model.getListOfReactions():
        reaction_fbc: libsbml.FbcReactionPlugin | None = (
            r.getPlugin("fbc") if "fbc" in packages else None
        )
        equation = ReactionEquation(
            reversible=r.getReversible() if r.isSetReversible() else True
        )
        reactant: libsbml.SpeciesReference
        for reactant in r.getListOfReactants():
            equation.reactants.append(
                SpeciesReference(
                    species=reactant.getSpecies(),
                    stoichiometry=(
                        reactant.getStoichiometry()
                        if reactant.isSetStoichiometry()
                        else None
                    ),
                    constant=(
                        reactant.getConstant() if reactant.isSetConstant() else True
                    ),
                    **_drop_unwritable(_parse_sbase_kwargs(reactant), reactant),
                )
            )
            product: libsbml.SpeciesReference
        for product in r.getListOfProducts():
            equation.products.append(
                SpeciesReference(
                    species=product.getSpecies(),
                    stoichiometry=(
                        product.getStoichiometry()
                        if product.isSetStoichiometry()
                        else None
                    ),
                    constant=product.getConstant() if product.isSetConstant() else True,
                    **_drop_unwritable(_parse_sbase_kwargs(product), product),
                )
            )
        modifier: libsbml.ModifierSpeciesReference
        for modifier in r.getListOfModifiers():
            if modifier.isSetSpecies():
                equation.modifiers.append(
                    SpeciesReference(
                        species=modifier.getSpecies(),
                        **_drop_unwritable(_parse_sbase_kwargs(modifier), modifier),
                    )
                )

        # kinetic law
        kinetic_law: KineticLaw | None = None
        if r.isSetKineticLaw():
            klaw: libsbml.KineticLaw = r.getKineticLaw()
            local_parameters: list[LocalParameter] = [
                LocalParameter(
                    value=lp.getValue() if lp.isSetValue() else None,
                    unit=lp.getUnits() if lp.isSetUnits() else None,
                    **_drop_replaced_by(_parse_sbase_kwargs(lp), lp),
                )
                for lp in klaw.getListOfLocalParameters()
            ]
            kinetic_law = KineticLaw(
                math=_math(klaw),
                local_parameters=local_parameters,
                **_parse_sbase_kwargs(klaw),
            )

        m.reactions.append(
            Reaction(
                equation=equation,
                formula=kinetic_law,
                reversible=r.getReversible() if r.isSetReversible() else None,
                compartment=r.getCompartment() if r.isSetCompartment() else None,
                fast=r.getFast() if r.isSetFast() else False,
                lowerFluxBound=(
                    reaction_fbc.getLowerFluxBound()
                    if reaction_fbc is not None and reaction_fbc.isSetLowerFluxBound()
                    else None
                ),
                upperFluxBound=(
                    reaction_fbc.getUpperFluxBound()
                    if reaction_fbc is not None and reaction_fbc.isSetUpperFluxBound()
                    else None
                ),
                geneProductAssociation=_gene_product_association(reaction_fbc),
                **_parse_sbase_kwargs(r),
            )
        )

    # initial assignment
    ia: libsbml.InitialAssignment
    for ia in model.getListOfInitialAssignments():
        m.assignments.append(
            InitialAssignment(
                symbol=ia.getSymbol(),
                value=_math(ia),
                **_parse_variable_kwargs(ia),
            )
        )

    # rules
    rule: libsbml.Rule
    for rule in model.getListOfRules():
        formula = _math(rule)
        typecode: int = rule.getTypeCode()
        if typecode == libsbml.SBML_ASSIGNMENT_RULE:
            m.rules.append(
                AssignmentRule(
                    variable=rule.getVariable(),
                    value=formula,
                    **_parse_variable_kwargs(rule),
                )
            )
        elif typecode == libsbml.SBML_RATE_RULE:
            m.rate_rules.append(
                RateRule(
                    variable=rule.getVariable(),
                    value=formula,
                    **_parse_variable_kwargs(rule),
                )
            )
        elif typecode == libsbml.SBML_ALGEBRAIC_RULE:
            m.algebraic_rules.append(
                AlgebraicRule(value=formula, **_parse_variable_kwargs(rule))
            )

    # events
    e: libsbml.Event
    for e in model.getListOfEvents():
        # an absent trigger, priority or delay is `None`, one without math is
        # an object whose math is `None`
        trigger: Trigger | None = None
        if e.isSetTrigger():
            t: libsbml.Trigger = e.getTrigger()
            trigger = Trigger(
                math=_math(t),
                initialValue=t.getInitialValue() if t.isSetInitialValue() else True,
                persistent=t.getPersistent() if t.isSetPersistent() else True,
                **_parse_sbase_kwargs(t),
            )
        priority: Priority | None = None
        if e.isSetPriority():
            pr: libsbml.Priority = e.getPriority()
            priority = Priority(
                math=_math(pr), **_drop_replaced_by(_parse_sbase_kwargs(pr), pr)
            )
        delay: Delay | None = None
        if e.isSetDelay():
            de: libsbml.Delay = e.getDelay()
            delay = Delay(math=_math(de), **_parse_sbase_kwargs(de))

        assignments: list[EventAssignment] = [
            EventAssignment(
                variable=ea.getVariable(),
                value=_math(ea),
                **_parse_variable_kwargs(ea),
            )
            for ea in e.getListOfEventAssignments()
        ]

        m.events.append(
            Event(
                trigger=trigger,
                assignments=assignments,
                useValuesFromTriggerTime=(
                    e.getUseValuesFromTriggerTime()
                    if e.isSetUseValuesFromTriggerTime()
                    else True
                ),
                priority=priority,
                delay=delay,
                **_parse_sbase_kwargs(e),
            )
        )

    # constraints
    constraint: libsbml.Constraint
    for constraint in model.getListOfConstraints():
        m.constraints.append(
            Constraint(
                math=_math(constraint),
                message=(
                    constraint.getMessageString() if constraint.isSetMessage() else None
                ),
                **_parse_sbase_kwargs(constraint),
            )
        )

    # fbc, on the plugin of this `model` rather than on one passed in by
    # `sbml_to_model`: the fbc model plugin attaches to a comp
    # `ModelDefinition` as well, which is parsed by recursing into this
    # function, see `_parse_comp_document`
    model_fbc: libsbml.FbcModelPlugin | None = (
        model.getPlugin("fbc") if "fbc" in packages else None
    )
    if model_fbc is not None:
        _parse_fbc_model(model_fbc, m)

    # comp, on the plugin of this `model` as well: a model definition holds
    # submodels and ports of its own
    model_comp: libsbml.CompModelPlugin | None = (
        model.getPlugin("comp") if "comp" in packages else None
    )
    if model_comp is not None:
        _parse_comp_model(model_comp, m)
        _parse_replaced_elements(model, m)

    # the content of the groups and layout packages is not parsed, see the
    # module docstring


def _parse_comp_document(doc_comp: libsbml.CompSBMLDocumentPlugin, m: Model) -> None:
    """Parse the comp content of a document into the `Model` of its model.

    A `<comp:modelDefinition>` and a `<comp:externalModelDefinition>` are
    children of the `<sbml>` element rather than of the `<model>`, so they
    belong to the document; `sbmlutils.factory` holds them in the
    `model_definitions` and `external_model_definitions` of the model of the
    document, which is the only model that can have them, and writes them on
    the document again.

    A model definition is a model of its own: it is read into a
    `ModelDefinition`, which is a `Model`, by recursing into
    `_parse_model_body`, so every core, fbc, distrib and comp element of it is
    read by the parser which reads them for the model of the document.

    Args:
        doc_comp: the comp plugin of the libsbml.SBMLDocument
        m: the `Model` of the document, which is populated
    """
    external: libsbml.ExternalModelDefinition
    for external in doc_comp.getListOfExternalModelDefinitions():
        m.external_model_definitions.append(
            ExternalModelDefinition(
                # `comp:source` is required, `comp:modelRef` is not: a
                # definition without one refers to the main model of its
                # source document. The empty string of a document which
                # states none is handed over and written as no attribute
                # again, see `ExternalModelDefinition`
                source=external.getSource(),
                modelRef=external.getModelRef(),
                md5=external.getMd5() if external.isSetMd5() else None,
                **_drop_unwritable(_parse_sbase_kwargs(external), external),
            )
        )

    definition: libsbml.ModelDefinition
    for definition in doc_comp.getListOfModelDefinitions():
        model_definition = ModelDefinition(
            **_drop_unwritable(_parse_sbase_kwargs(definition), definition)
        )
        _parse_model_body(definition, model_definition)
        m.model_definitions.append(model_definition)


def _convert_level2(doc: libsbml.SBMLDocument) -> None:
    """Upgrade local parameters, model defaults and stoichiometry math together.

    libSBML assigns generatedId_0, generatedId_1, ... to anonymous references
    with stoichiometry math without reserving IDs already used by the model.
    Give those references unique IDs before the converter generates their
    assignment rules. Level 2 Version 1 must first gain support for these IDs.
    """
    if doc.getLevel() != 2 or not doc.isSetModel():
        return
    if doc.getVersion() == 1 and not doc.setLevelAndVersion(2, 4, False):
        raise ValueError("libSBML could not upgrade the Level 2 Version 1 model.")
    used = {doc.getModel().getId()}
    references: list[libsbml.SpeciesReference] = []
    for element in all_elements(doc):
        if element.isSetIdAttribute():
            used.add(element.getIdAttribute())
        if (
            isinstance(element, libsbml.SpeciesReference)
            and element.isSetStoichiometryMath()
        ):
            references.append(element)
    index = 0
    metadata: dict[str, libsbml.StoichiometryMath] = {}
    for reference in references:
        if not reference.isSetId():
            while f"stoichiometry_{index}" in used:
                index += 1
            if (
                reference.setId(f"stoichiometry_{index}")
                != libsbml.LIBSBML_OPERATION_SUCCESS
            ):
                raise ValueError(
                    "Could not name the Level 2 stoichiometry rule target."
                )
            index += 1
        # The converter transfers the formula but drops the owner's metadata.
        math = reference.getStoichiometryMath()
        if (
            math.isSetMetaId()
            or math.isSetNotes()
            or math.isSetAnnotation()
            or math.isSetSBOTerm()
        ):
            metadata[reference.getId()] = math.clone()

    # The caller controls validation separately from conversion.
    if not doc.setLevelAndVersion(3, 1, False):
        raise ValueError("libSBML could not convert the Level 2 model to Level 3.")
    if metadata:
        for rule in doc.getModel().getListOfRules():
            if rule.isAssignment() and (math := metadata.pop(rule.getVariable(), None)):
                for field in ("MetaId", "SBOTerm", "Notes", "Annotation"):
                    if getattr(math, f"isSet{field}")():
                        value = getattr(math, f"get{field}")()
                        if (
                            getattr(rule, f"set{field}")(value)
                            != libsbml.LIBSBML_OPERATION_SUCCESS
                        ):
                            raise ValueError(
                                f"Could not transfer {field} to the stoichiometry rule."
                            )
        if metadata:
            raise ValueError("Could not locate converted stoichiometry rules.")


def _convert_fbc_v1(doc: libsbml.SBMLDocument) -> None:
    """Convert a document which declares fbc version 1 to fbc version 2, in place.

    fbc version 1 states a flux bound as an `fbc:fluxBound` element of the
    model, which names its reaction, its operation and its value; from fbc
    version 2 on a bound is a parameter which the reaction references. There
    is no `Model` field for the version 1 element, and `create_model` writes
    fbc version 2 or 3 in any case, so the document is brought to the version
    which is written before it is read, by libsbml's own converter: every
    bound becomes a parameter of the generated id `fb_<reaction>_<operation>`
    which carries its value. This is the same conversion the structural
    comparison of the round trip applies, see the docstring of
    `tests/structural.py`.

    The converter also sets `fbc:strict="true"`, which is an attribute fbc
    version 1 does not have and a claim the source never made. It is unset
    again on every model of the document, so that the model is read without a
    `strict` and written as `fbc:strict="false"`: a strict model requires the
    `constant` attribute of every species reference to be `true`, which turns
    11 of the 12 fbc version 1 cases of the SBML test suite from valid into
    invalid, 54 errors of libsbml 2020714 each, and a round trip must not
    turn a valid model into an invalid one.

    The whole document is converted, so a `comp:modelDefinition` of it is read
    as fbc version 2 as well, and its invented `strict` is unset as well.

    Args:
        doc: the SBMLDocument to convert, which the caller owns; a document
            which does not declare fbc version 1 is not touched

    Raises:
        ValueError: if libsbml cannot convert the document
    """
    fbc: libsbml.SBMLDocumentPlugin | None = doc.getPlugin("fbc")
    if fbc is None or fbc.getPackageVersion() != 1:
        return

    properties = libsbml.ConversionProperties()
    properties.addOption("convert fbc v1 to fbc v2", True)
    status: int = doc.convert(properties)
    if status != libsbml.LIBSBML_OPERATION_SUCCESS:
        raise ValueError(f"libsbml cannot convert fbc v1 to fbc v2: {status}")

    # every model of the document, which is the model and every comp model
    # definition; `getListOfAllElements` yields both
    element: libsbml.SBase
    for element in all_elements(doc):
        element_fbc: libsbml.SBasePlugin | None = element.getPlugin("fbc")
        if isinstance(element_fbc, libsbml.FbcModelPlugin):
            element_fbc.unsetStrict()


def _record_preservation_loss(
    code: str, message: str, sbase: Any, *, count: int = 1
) -> None:
    """Record a known parser loss without retaining the native element."""
    record_construction_diagnostic(
        code,
        message,
        severity="warning",
        count=count,
        example=f"{sbase.getElementName()}({sbase.getIdAttribute() or sbase.getMetaId()})",
    )


def _record_document_metadata(identifier: str = "") -> None:
    """Report document metadata consistently for both parser backends."""
    record_construction_diagnostic(
        "document_metadata",
        "Document-level metadata is not parsed.",
        example=f"sbml({identifier})",
    )


def _has_list_fields(element: libsbml.ListOf) -> bool:
    """Detect metadata on the container separately from its members."""
    if (
        element.isSetIdAttribute()
        or element.isSetName()
        or element.isSetMetaId()
        or element.isSetNotes()
        or element.isSetAnnotation()
        or element.isSetSBOTerm()
    ):
        return True
    for i in range(element.getNumPlugins()):
        plugin = element.getPlugin(i)
        if (
            isinstance(plugin, libsbml.DistribSBasePlugin)
            and plugin.getNumUncertainties()
        ):
            return True
        if isinstance(plugin, libsbml.FbcSBasePlugin) and plugin.getNumKeyValuePairs():
            return True
        if isinstance(plugin, libsbml.CompSBasePlugin) and (
            plugin.isSetReplacedBy() or plugin.getNumReplacedElements()
        ):
            return True
    return False


def _source_elements(doc: libsbml.SBMLDocument) -> Generator[libsbml.SBase]:
    """Include nested Level 2 math owners omitted by libSBML's element list."""
    yield doc
    level2 = doc.getLevel() == 2
    for element in all_elements(doc):
        yield element
        if (
            level2
            and isinstance(element, libsbml.SpeciesReference)
            and element.isSetStoichiometryMath()
        ):
            yield element.getStoichiometryMath()


# Only populated for containers with fields. Keep factory objects here because
# Level 2 conversion can replace the source list or its entire parent.
type _ListFields = dict[tuple[str, str, str | int, str], Sbase]


def _read_list_fields(
    element: libsbml.ListOf, lists: _ListFields, event_index: int
) -> None:
    """Remember this list's owner within its own model definition."""
    owner = element.getParentSBMLObject()
    tag = element.getElementName()
    package = element.getPackageName()
    if package != "core":
        tag = f"{package}:{tag}"
    if isinstance(owner, libsbml.KineticLaw) and tag in {
        "listOfParameters",
        "listOfLocalParameters",
    }:
        owner = owner.getParentSBMLObject()
        tag = "listOfLocalParameters"
    if tag in OWNER_LISTS and element.size():
        return  # parsed directly on the owner in _parse_sbase_kwargs
    if tag not in LIST_OWNERS or (package != "core" and not element.size()):
        _record_preservation_loss(
            "list_metadata",
            "The factory cannot write fields on this list.",
            element,
        )
        return
    collection = LIST_OWNERS[tag]
    key: str | int = ""
    if collection == "events":
        # Events need no ID. They retain source order within a model.
        key = event_index
    elif collection:
        key = owner.getIdAttribute()
    while owner is not None and not isinstance(owner, libsbml.Model):
        owner = owner.getParentSBMLObject()
    scope = owner.getId() if isinstance(owner, libsbml.ModelDefinition) else ""
    lists[scope, collection, key, tag] = _list_sbase(element)


def _list_sbase(element: libsbml.ListOf) -> Sbase:
    """Keep package metadata and unmanaged XML on the container."""
    fields = _parse_sbase_kwargs(element)
    fields["sid"] = element.getIdAttribute() or None
    metadata = Sbase(**fields)
    if element.isSetAnnotation():
        # Keep application-specific children separately from the editable CVTerms.
        annotation = libsbml.RDFAnnotationParser.deleteRDFCVTermAnnotation(
            element.getAnnotation()
        )
        if annotation is not None and annotation.getNumChildren():
            metadata._annotation_extra = annotation.toXMLString()
    return metadata


def _attach_list_fields(model: Model, lists: _ListFields) -> None:
    """Attach the fields to mutable owners so that reordering keeps them together."""
    if not lists:
        return
    scopes = {child.sid: child for child in model.model_definitions}
    indices: dict[tuple[str, str], dict[str, Sbase]] = {}
    for (scope, collection, key, tag), fields in lists.items():
        parent = scopes[scope] if scope else model
        owner: Any = parent
        if collection:
            items = getattr(parent, collection)
            if isinstance(key, int):
                owner = items[key]
            else:
                if (scope, collection) not in indices:
                    indices[scope, collection] = {obj.sid: obj for obj in items}
                owner = indices[scope, collection][key]
            if tag == "listOfLocalParameters":
                if not isinstance(owner, Reaction) or owner.formula is None:
                    raise ValueError("Missing owner of local parameter list")
                owner = owner.formula
        owner.list_metadata[tag] = fields


def _scan_preservation_losses(doc: libsbml.SBMLDocument) -> _ListFields:
    """Inspect known unsupported constructs in one linear native traversal."""
    lists: _ListFields = {}
    event_index = -1
    for native_element in _source_elements(doc):
        element: Any = native_element
        package = element.getPackageName()
        if package not in {"core", "comp", "fbc", "distrib"}:
            if not isinstance(element, libsbml.ListOf):
                _record_preservation_loss(
                    "unsupported_package_content",
                    f"Content of package {package!r} is not parsed.",
                    element,
                )
            continue
        if isinstance(element, libsbml.ListOfEvents):
            event_index = -1
        elif isinstance(element, libsbml.Event):
            event_index += 1
        if isinstance(element, libsbml.ListOf) and _has_list_fields(element):
            _read_list_fields(element, lists, event_index)
        if element.isSetModelHistory() and not isinstance(element, libsbml.Model):
            _record_preservation_loss(
                "model_history",
                "History on a non-model element is not parsed.",
                element,
            )
        if element is doc and (
            element.isSetNotes()
            or element.isSetAnnotation()
            or element.isSetMetaId()
            or element.isSetSBOTerm()
        ):
            _record_document_metadata(element.getIdAttribute() or element.getMetaId())
        annotation = element.getAnnotation()
        if annotation is not None and not isinstance(element, libsbml.ListOf):
            for index in range(annotation.getNumChildren()):
                child = annotation.getChild(index)
                if (
                    child.isElement()
                    and child.getURI() != "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
                ):
                    _record_preservation_loss(
                        "custom_annotation",
                        "Non-RDF annotation content is not parsed.",
                        element,
                    )
        if (
            package == "fbc"
            and element.getElementName()
            in {"geneProductAssociation", "and", "or", "geneProductRef"}
            and (
                element.isSetIdAttribute()
                or element.isSetName()
                or element.isSetMetaId()
                or element.isSetSBOTerm()
                or element.isSetNotes()
                or element.isSetAnnotation()
            )
        ):
            _record_preservation_loss(
                "association_metadata",
                "FBC association metadata is lost in infix conversion.",
                element,
            )
        for attribute in ("Reaction2", "Variable2", "SubstanceConversionFactor"):
            is_set = getattr(element, f"isSet{attribute}", None)
            if is_set is not None and is_set():
                _record_preservation_loss(
                    "unsupported_parser_attribute",
                    f"Attribute {attribute[0].lower() + attribute[1:]!r} is not parsed.",
                    element,
                )
    return lists


def sbml_to_model(
    source: DocumentSource,
    validate: bool = False,
    promote: bool = False,
    validation_options: ValidationOptions | None = None,
    *,
    strict_preservation: bool = False,
) -> Model:
    """Parse an SBML document into the `Model` of `sbmlutils.factory`, see the module docstring.

    Args:
        source: an SBML file path, XML string or immutable Rust document.
            Snapshots have no implicit base directory for external files.
        validate: whether to validate the document while reading it
        promote: whether to promote local parameters to global parameters
        strict_preservation: reject reported source content losses
        validation_options: which validation checks to run, only used when
            `validate` is `True`

    Returns:
        the parsed `Model`, with `parsed` set to `True` so that it is
        written back out without the authoring hints of a model definition

    Raises:
        PreservationError: if strict preservation rejects reported content losses
        ValueError: if `source` cannot be read, see
            `sbmlutils.io.sbml.read_sbml`, or holds no model
        ValueError: if libSBML cannot convert a Level 2 document to Level 3
            or upgrade fbc version 1 to version 2
    """
    source, prepared = _split_source(source)
    if session := current_session():
        from sbmlutils._native.reader import try_read

        start = len(session.fallbacks)
        parsed = try_read(
            session,
            source,
            prepared=prepared,
            promote=promote,
            strict_preservation=strict_preservation,
            validation_options=(validation_options or ValidationOptions())
            if validate
            else None,
        )
        if parsed is not None:
            parsed._reader_backend = "rust"
            parsed._reader_fallbacks = tuple(session.fallbacks[start:])
            return parsed

    doc: libsbml.SBMLDocument = read_sbml(
        source=source,
        promote=promote,
        validate=validate,
        validation_options=validation_options,
    )
    # Validate the original input before changing its level or packages.
    _convert_fbc_v1(doc)
    if not doc.isSetModel():
        raise ValueError(
            f"The SBML has no model, there is nothing to parse into a 'Model': "
            f"'{source if isinstance(source, Path) else 'SBML string'}'"
        )

    # every element is constructed without the authoring hints, which are
    # advice for a model definition being written and say nothing about a
    # document which is being read: a source which libsbml accepts must be
    # read without a word, and what the source does not state is reported by
    # validating it, here and on the document written from it. `Model.parsed`
    # is the same suppression for the writing of the model, which happens
    # outside this context, see `Model.create_sbml`.
    with (
        collect_construction_diagnostics() as preservation,
        Sbase.no_authoring_hints(),
        _document_packages(doc) as packages,
    ):
        # Check list metadata before libSBML replaces Level 2 kinetic-law lists.
        lists = _scan_preservation_losses(doc)
        _convert_level2(doc)
        model: libsbml.Model = doc.getModel()
        m = Model(**_drop_unwritable(_parse_sbase_kwargs(model), model))
        # the packages are declared on the `<sbml>` element, so they belong to
        # the document rather than to one of its models; everything which is
        # per model is parsed by `_parse_model_body`, which the model
        # definitions of the document go through as well
        m.packages = packages

        _parse_model_body(model, m)

        # the two document level lists of comp, which are children of the
        # `<sbml>` element and not of a model
        doc_comp: libsbml.CompSBMLDocumentPlugin | None = (
            doc.getPlugin("comp") if Package.COMP_V1 in packages else None
        )
        if doc_comp is not None:
            _parse_comp_document(doc_comp, m)
        _attach_list_fields(m, lists)

    m._reader_backend = "libsbml"
    if session is not None:
        m._reader_fallbacks = tuple(session.fallbacks[start:])
    m._preservation_diagnostics = preservation.diagnostics
    if strict_preservation and m.preservation_diagnostics:
        raise PreservationError(m.preservation_diagnostics)

    return m
