"""The model, its definitions and the document, and `create_model`.

`Model` holds the elements of a model definition and writes them in
the order SBML needs, `ModelDefinition` is a model inside a comp
document, `Document` writes the SBML document and `create_model`
writes, validates and reports it.
"""

from __future__ import annotations

import datetime
import inspect
import logging
import time
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import ExitStack
from copy import deepcopy
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from types import UnionType
from typing import (
    TYPE_CHECKING,
    Any,
    ClassVar,
    Literal,
    TypeAliasType,
    TypedDict,
    Union,
    get_args,
    get_origin,
    get_type_hints,
    overload,
)

from pymetadata.core.creator import Creator
from rich.console import Console
from rich.syntax import Syntax
from rich.text import Text

from sbmlutils._libsbml import available as has_libsbml
from sbmlutils._libsbml import libsbml
from sbmlutils._native import current_session
from sbmlutils.console import console, path_text
from sbmlutils.factory._core import (
    SBML_LEVEL,
    SBML_VERSION,
    AnnotationsType,
    AnnotationType,
    KeyValuePair,
    OptionalAnnotationsType,
    Sbase,
    _append_to_xhtml_body,
    _check_attribute,
    _comp_plugin,
    _create_object,
    _sid_ref,
    _xhtml_body_content,
    collect_attribute_losses,
    collect_authoring_hints,
    collect_content_losses,
    create_objects,
)
from sbmlutils.factory._lists import collect_replacement_lists
from sbmlutils.factory._lookup import SIdList, _Alias, _Collection, _OptionalCollection
from sbmlutils.factory.comp import (
    Deletion,
    ExternalModelDefinition,
    Port,
    ReplacedElement,
    SbaseRef,
    Submodel,
)
from sbmlutils.factory.core_elements import (
    AlgebraicRule,
    AssignmentRule,
    Compartment,
    Constraint,
    Event,
    Function,
    InitialAssignment,
    Parameter,
    RateRule,
    Reaction,
    Species,
    _ModelSymbols,
)
from sbmlutils.factory.distrib import _UncertChild
from sbmlutils.factory.fbc import GeneProduct, Objective, UserDefinedConstraint
from sbmlutils.factory.layout import Layout
from sbmlutils.factory.units import ModelUnits, Unit, UnitDefinition, Units
from sbmlutils.io import exports, sbml_to_antimony, write_sbml
from sbmlutils.io.files import check_output_path, read_text
from sbmlutils.io.watch import ModelWatch
from sbmlutils.metadata import annotator
from sbmlutils.notes import Notes, merge_notes
from sbmlutils.utils import (
    FrozenClass,
    create_metaid,
    document_content,
    metaid_scope,
)
from sbmlutils.validation import (
    ConstructionDiagnostic,
    ConstructionError,
    PreservationError,
    SBMLValidationError,
    ValidationOptions,
    ValidationResult,
    check,
    collect_construction_diagnostics,
    validate_doc,
)

if TYPE_CHECKING:
    from sbmlutils.native import RustDocument

logger = logging.getLogger(__name__)


def set_model_history(
    sbase: libsbml.SBase,
    creators: list[Creator],
    set_timestamps: bool = True,
    *,
    created: str | None = None,
    modified: list[str] | None = None,
) -> None:
    """Set the model history from given creators.

    :param sbase: SBML model
    :param creators: list of creators
    :param set_timestamps: use the current time, or the legacy 1900 placeholder
        if false, when both dates are omitted
    :param created: optional creation timestamp in W3CDTF format
    :param modified: ordered modification timestamps, or an empty list to
        omit modification dates
    """
    created, dates = _history_dates(creators, created, modified, set_timestamps)
    if not sbase.isSetMetaId():
        # a model history is attached to the metaid of the model, so a
        # document which has no metaid at all (SBML L1) cannot carry one
        metaid = create_metaid(sbase=sbase)
        _check_attribute(
            sbase.setMetaId(metaid),
            sbase,
            "metaid",
            metaid,
            f"Model({sbase.getId()})",
        )

    h = libsbml.ModelHistory()
    for creator in creators:
        c: libsbml.ModelCreator = libsbml.ModelCreator()
        if creator.familyName:
            check(c.setFamilyName(creator.familyName), "set creator familyName")
        if creator.givenName:
            check(c.setGivenName(creator.givenName), "set creator givenName")
        if creator.email:
            check(c.setEmail(creator.email), "set creator email")
        if creator.organization:
            check(c.setOrganization(creator.organization), "set creator organization")
        check(h.addCreator(c), "add creator")

    if created is not None:
        check(h.setCreatedDate(libsbml.Date(created)), "set creation date")
    for date in dates:
        check(h.addModifiedDate(libsbml.Date(date)), "add modified date")
    check(sbase.setModelHistory(h), "set model history")


def _history_date(value: str) -> str:
    """Reject invalid calendar dates before libSBML normalizes them."""
    try:
        date = datetime.datetime.fromisoformat(value)
    except (TypeError, ValueError) as error:
        raise ValueError(f"Invalid model history date: {value!r}") from error
    if date.microsecond:
        raise ValueError("Model history dates require whole seconds.")
    if date.tzinfo is None:
        date = date.replace(tzinfo=datetime.UTC)
    offset = date.utcoffset()
    if offset and offset.total_seconds() % 60:
        raise ValueError("Model history time zone offsets require whole minutes.")
    return date.isoformat(timespec="seconds").replace("+00:00", "Z")


def _history_dates(
    creators: list[Creator],
    created: str | None,
    modified: list[str] | None,
    set_timestamps: bool,
) -> tuple[str | None, list[str]]:
    """Resolve the same explicit and implicit dates for both writers."""
    if not creators:
        if created is not None or modified:
            raise ValueError("Model history dates require at least one creator.")
        return None, []
    if created is None and modified is None:
        timestamp = _timestamp_now() if set_timestamps else "1900-01-01T00:00:00Z"
        return timestamp, [timestamp]
    return (
        _history_date(created) if created is not None else None,
        [_history_date(date) for date in modified or ()],
    )


def _timestamp_now() -> str:
    """Get the current W3CDTF timestamp without creating native objects."""
    return datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def date_now() -> libsbml.Date:
    """Get current time stamp for history.

    :return: current libsbml Date
    """
    return libsbml.Date(_timestamp_now())


def _iter_sbases_with_model(
    value: Any, in_model: bool = True, seen: set[int] | None = None
) -> Iterator[tuple[Sbase, bool]]:
    """Iterate every `Sbase` reachable from a value with how it is written.

    The walk descends into the attributes of every `Sbase` and into lists,
    tuples, sets and the values of dicts. So it finds an element wherever a
    model definition nests it: in a list of the model, among the parameters
    and rules of a reaction, the local parameters of a kinetic law, the
    assignments of an event or the glyphs of a layout.

    It also carries **whether the element is written with the
    `libsbml.Model`** of the document, which is what its port needs: the port
    of an element lives in the `<comp:listOfPorts>` of a model, so an element
    written without one cannot have a port at all. Two places write an
    element without the model, which is where the flag turns over:

    - everything below an `UncertParameter` or an `UncertSpan`, since
      `_UncertChild._set_fields` hands `None` down,
    - everything below the nested `sBaseRef` of a comp reference, since
      `SbaseRef._set_fields` hands `None` down for it.

    The walk yields every `Sbase` once, so an element which is reachable both
    ways keeps the first answer, which is the one that wrote it.

    Args:
        value: the value to walk, e.g. a `Model`
        in_model: whether the value and everything below it is written with
            the `libsbml.Model`; `True` for a whole model
        seen: the ids of the `Sbase` objects already yielded, which the
            recursion shares; every `Sbase` is yielded once, which also ends
            the walk on a cycle

    Yields:
        every `Sbase` reachable from the value, with whether it is written
        with the model
    """
    if seen is None:
        seen = set()
    if isinstance(value, Sbase):
        if id(value) in seen:
            return
        seen.add(id(value))
        yield value, in_model
        # the children of an uncert parameter or span are written without the
        # model, whatever wrote the child itself
        below = in_model and not isinstance(value, _UncertChild)
        for name, attribute in vars(value).items():
            # a scalar holds no element, not descending into it keeps the walk
            # from creating a generator for every string and number
            if isinstance(attribute, (Sbase, list, tuple, set, frozenset, dict)):
                nested = below and not (
                    isinstance(value, SbaseRef) and name == "sBaseRef"
                )
                yield from _iter_sbases_with_model(attribute, nested, seen)
    elif isinstance(value, (list, tuple, set, frozenset, dict)):
        for item in value.values() if isinstance(value, dict) else value:
            if isinstance(item, Unit):
                item = item.metadata
            if isinstance(item, (Sbase, list, tuple, set, frozenset, dict)):
                yield from _iter_sbases_with_model(item, in_model, seen)


class Package(StrEnum):
    """Supported/tested packages.

    The definition order is the order the packages are declared on the
    `<sbml>` element in, see `packages_in_canonical_order`.
    """

    COMP = "comp"
    COMP_V1 = "comp-v1"
    DISTRIB = "distrib"
    DISTRIB_V1 = "distrib-v1"
    FBC = "fbc"
    FBC_V2 = "fbc-v2"
    FBC_V3 = "fbc-v3"


#: the libsbml package namespace of every `Package`, as `(name, package
#: version)`. The members which name no version map to the namespace `Model`
#: normalizes them to, see `Model.check_packages`.
_PACKAGE_NAMESPACES: dict[Package, tuple[str, int]] = {
    Package.COMP: ("comp", 1),
    Package.COMP_V1: ("comp", 1),
    Package.DISTRIB: ("distrib", 1),
    Package.DISTRIB_V1: ("distrib", 1),
    Package.FBC: ("fbc", 3),
    Package.FBC_V2: ("fbc", 2),
    Package.FBC_V3: ("fbc", 3),
}


def packages_in_canonical_order(packages: Iterable[Package]) -> list[Package]:
    """Order the packages of a model canonically, without repetition.

    The packages of a model were collected in a `set`, which the namespace
    declarations and the `required` attributes of the `<sbml>` element were
    written from in iteration order: the order of a set of `Package` members
    depends on the hash seed, so the same model definition wrote a different
    `<sbml>` element in every process. The declaration order of a namespace
    carries no meaning in XML, but a file which changes between two runs
    cannot be compared byte by byte at all. The definition order of `Package`
    is the order used instead, which is the alphabetical one, `comp`,
    `distrib`, `fbc`.

    Args:
        packages: the packages of a model, in any order and with repetition

    Returns:
        the packages in the definition order of `Package`, each one once
    """
    given = set(packages)
    return [package for package in Package if package in given]


class ModelDict(TypedDict, total=False):
    """ModelDict.

    The ModelDict allows to define the Model as dictionary and then
    use:

      md: ModelDict
      Model(**md)

    For model construction. If possible use the Model object directly.
    """

    sid: str
    name: str | None
    sboTerm: str | None
    metaId: str | None
    annotations: OptionalAnnotationsType
    notes: str | None
    keyValuePairs: list[KeyValuePair] | None
    packages: list[Package] | None
    creators: list[Creator] | None
    created: str | None
    modified: list[str] | None
    model_units: ModelUnits | None
    conversionFactor: str | Parameter | None
    objects: Iterable[Sbase] | None

    units: type[Units] | list[UnitDefinition] | Mapping[str, str] | None
    functions: list[Function] | None
    compartments: list[Compartment] | None
    species: list[Species] | None
    parameters: list[Parameter] | None
    assignments: list[InitialAssignment] | None
    rules: list[AssignmentRule] | None
    rate_rules: list[RateRule] | None
    algebraic_rules: list[AlgebraicRule] | None
    reactions: list[Reaction] | None
    events: list[Event] | None
    constraints: list[Constraint] | None
    # comp
    external_model_definitions: list[ExternalModelDefinition] | None
    model_definitions: list[ModelDefinition] | None
    submodels: list[Submodel] | None
    ports: list[Port] | None
    replaced_elements: list[ReplacedElement] | None
    deletions: list[Deletion] | None
    # fbc
    strict: bool | None
    user_defined_constraints: list[UserDefinedConstraint] | None
    objectives: list[Objective] | None
    gene_products: list[GeneProduct] | None
    # layout
    layouts: list[Layout] | None


def _math_symbols(math: libsbml.ASTNode | None) -> set[str]:
    """Get the names the math refers to.

    Args:
        math: the math, `None` for an element without math

    Returns:
        the name of every `AST_NAME` node of the math
    """
    if math is None:
        return set()
    symbols: set[str] = set()
    nodes: list[libsbml.ASTNode] = [math]
    while nodes:
        node = nodes.pop()
        if node.getType() == libsbml.AST_NAME:
            symbols.add(node.getName())
        nodes.extend(node.getChild(k) for k in range(node.getNumChildren()))
    return symbols


def _has_comp_replacement(sbase: libsbml.SBase) -> bool:
    """Say whether an element replaces an element of a submodel or is replaced.

    Args:
        sbase: the element

    Returns:
        `True` if the element carries a `<comp:replacedElement>` or a
        `<comp:replacedBy>`, `False` if not or if the document has no comp
    """
    plugin: libsbml.CompSBasePlugin | None = sbase.getPlugin("comp")
    if plugin is None:
        return False
    return bool(plugin.getNumReplacedElements() > 0 or plugin.isSetReplacedBy())


def _warn_never_changed(model: libsbml.Model) -> None:
    """Report the parameters and compartments which vary and never change.

    `constant=False` says that the value of a parameter or the size of a
    compartment changes during the simulation. That takes something which
    changes it: an assignment rule or a rate rule with the element as its
    variable, an event assignment to it, or an algebraic rule, which names no
    variable and determines one of the symbols of its math, so that every one
    of them counts. A parameter which is the variable of a component of a
    `<fbc:userDefinedConstraint>` counts as well: it is a variable of the
    optimization problem, whose value the solver determines, which is why fbc
    requires it to be `constant=False`. An initial assignment does not count,
    it sets the value once and does so for a constant as well. An element with none of them is
    a constant which says it is not, which is as a rule the trace of a rule
    which was forgotten or of a target which was misspelled.

    In a hierarchical model what changes an element can live in another
    model, so the elements of the comp interface are left out: one with a
    `<comp:port>` is there to be replaced by the model which instantiates
    this one, and one which replaces an element of a submodel, or is replaced
    by one, is the target of the rules of that submodel.

    This reads the created libsbml model rather than the model definition,
    because that is where the targets are complete: a `Parameter` with a
    formula creates its assignment rule, and a rule creates the parameter it
    assigns to if it is missing. It reports once per kind of element, with
    every id, and changes nothing: whether the rule or the `constant` is
    wrong is not something which can be decided here.

    It is an authoring hint, advice for a model definition being written. A
    model which was parsed from a file says what its source said, so nothing
    is reported inside `Sbase.no_authoring_hints`.

    Args:
        model: the libsbml model after all of its content was created
    """
    if not Sbase._authoring_hints.get():
        return

    changed: set[str] = set()
    for k in range(model.getNumRules()):
        rule: libsbml.Rule = model.getRule(k)
        if rule.isAlgebraic():
            changed |= _math_symbols(rule.getMath())
        else:
            changed.add(rule.getVariable())
    for k in range(model.getNumEvents()):
        event: libsbml.Event = model.getEvent(k)
        for j in range(event.getNumEventAssignments()):
            event_assignment: libsbml.EventAssignment = event.getEventAssignment(j)
            changed.add(event_assignment.getVariable())

    fbc_model: libsbml.FbcModelPlugin | None = model.getPlugin("fbc")
    if fbc_model is not None:
        for k in range(fbc_model.getNumUserDefinedConstraints()):
            constraint: libsbml.UserDefinedConstraint = (
                fbc_model.getUserDefinedConstraint(k)
            )
            for j in range(constraint.getNumUserDefinedConstraintComponents()):
                component: libsbml.UserDefinedConstraintComponent = (
                    constraint.getUserDefinedConstraintComponent(j)
                )
                changed.add(component.getVariable())

    comp_model: libsbml.CompModelPlugin | None = model.getPlugin("comp")
    if comp_model is not None:
        for k in range(comp_model.getNumPorts()):
            port: libsbml.Port = comp_model.getPort(k)
            if port.isSetIdRef():
                changed.add(port.getIdRef())

    compartments: list[libsbml.Compartment] = [
        model.getCompartment(k) for k in range(model.getNumCompartments())
    ]
    parameters: list[libsbml.Parameter] = [
        model.getParameter(k) for k in range(model.getNumParameters())
    ]
    elements: dict[str, list[libsbml.Compartment] | list[libsbml.Parameter]] = {
        "Compartment": compartments,
        "Parameter": parameters,
    }
    for kind, sbases in elements.items():
        never_changed: list[str] = [
            sbase.getId()
            for sbase in sbases
            if not sbase.getConstant()
            and sbase.getId() not in changed
            and not _has_comp_replacement(sbase)
        ]
        _report_never_changed(model.getId(), kind, never_changed)


def _report_never_changed(model_id: str, kind: str, never_changed: list[str]) -> None:
    """Share the grouped authoring warning between both model writers."""
    if never_changed:
        logger.warning(
            "%s '%s' element(s) %s of the model '%s' are 'constant=False', "
            "but none is ever changed by an assignment rule, a rate rule, "
            "an algebraic rule, an event assignment or a user defined "
            "constraint of fbc. Set 'constant=True' or add what changes "
            "them.",
            len(never_changed),
            kind,
            never_changed,
            model_id,
        )


def _collect_element_packages(
    packages: set[Package], sbase: Sbase, in_model: bool, level: int, version: int
) -> None:
    """Track package use while walking or encoding an element."""
    if Package.COMP_V1 not in packages and (
        # a port which cannot be written is not comp content
        (
            getattr(sbase, "port", None) not in (None, False)
            and sbase._port_loss(in_model, level, version) is None
        )
        or bool(getattr(sbase, "replacedBy", None))
    ):
        packages.add(Package.COMP_V1)
    if getattr(sbase, "uncertainties", None):
        packages.add(Package.DISTRIB_V1)
    if (
        # the key-value pairs of fbc version 3, which any element can
        # carry, and the three fbc lists of a model
        getattr(sbase, "keyValuePairs", None)
        or isinstance(sbase, (GeneProduct, Objective, UserDefinedConstraint))
        # the fbc attributes of a species and of a reaction
        or (
            isinstance(sbase, Species)
            and (sbase.charge is not None or sbase.chemicalFormula is not None)
        )
        or (
            isinstance(sbase, Reaction)
            and (
                sbase.lowerFluxBound
                or sbase.upperFluxBound
                or sbase.geneProductAssociation
            )
        )
    ):
        packages.add(Package.FBC_V3)


@dataclass(frozen=True)
class _Content:
    """What one walk of a model or of a document finds."""

    #: the packages the content requires, see `_scan`
    packages: set[Package]
    #: the metaids the content states
    metaids: set[str]


def _scan(root: Model | Document, level: int, version: int) -> _Content:
    """Read the packages and the metaids of a model or a document off one walk.

    Every `Sbase` reachable from the root is walked, see
    `_iter_sbases_with_model`, rather than a list of the places an element can
    be nested in, which would miss the next one. The model definitions of a
    model are reachable from it, so one walk covers them: a model definition
    adds what its own fields and lists require, see `Model._model_packages`,
    and its elements are elements of the walk like any other.

    Nested elements can require comp through `port` or `replacedBy` even
    when the model has no explicit comp lists. Only writable ports count.
    As in the writer, `Sbase._port_loss` checks whether the reference
    is valid for the target document.

    Whoever writes a document needs both answers, the packages to declare and
    the metaids a generated one must not collide with, which is why one walk
    reads both, see `sbmlutils.utils.document_content`.

    Args:
        root: the model or the document to walk
        level: the SBML level of the document being written
        version: the SBML version of the document being written

    Returns:
        the packages the content requires, at the version the factory writes,
        and the metaids it states; fbc content contributes `Package.FBC_V3`,
        since the content says that it is fbc content and not which version
        of fbc writes it
    """
    packages: set[Package] = set()
    metaids: set[str] = set()
    for sbase, in_model in _iter_sbases_with_model(root):
        if isinstance(sbase, Model):
            packages |= sbase._model_packages()
        _collect_element_packages(packages, sbase, in_model, level, version)
        if sbase.metaId:
            metaids.add(sbase.metaId)
        # A SpeciesReference is a dataclass outside the Sbase hierarchy.
        if isinstance(sbase, Reaction):
            equation = sbase.equation
            for refs in (equation.reactants, equation.products, equation.modifiers):
                metaids.update(ref.metaId for ref in refs if ref.metaId)
    return _Content(packages, metaids)


def _unit_signature(unit: UnitDefinition) -> int | list[tuple[str, float, Decimal]]:
    """Compare unordered SBML factors, folding decimal scale into the multiplier."""
    factors = unit.units
    if factors is None:
        if isinstance(unit.definition, int):
            return unit.definition
        factors = unit._units_from_definition()
    return sorted(
        (f.kind, f.exponent, Decimal(str(f.multiplier)).scaleb(f.scale))
        for f in factors
    )


class Model(Sbase, FrozenClass):
    """An editable model with indexed element lists.

    Use `model["cell"]` for a unique direct SId or `model.compartment.cell`
    for a typed lookup. The collections support normal list operations.

    The field annotations below document the model structure. `Model` used to
    declare `pydantic.BaseModel` as a base, but `Model.__init__` never reached
    `BaseModel.__init__` and `FrozenClass.__setattr__` shadowed pydantic's, so
    no validation ever ran and `deepcopy`, `==` and `model_dump` raised.
    `FrozenClass` rejects unknown attributes, which is what the freeze was for.
    """

    _hint_sbo_term: ClassVar[bool] = False

    sid: str
    name: str | None
    sboTerm: str | None
    metaId: str | None
    annotations: AnnotationsType
    notes: str | None
    keyValuePairs: list[KeyValuePair] | None
    port: Any | None
    packages: list[Package]
    creators: list[Creator]
    created: str | None
    modified: list[str] | None
    model_units: ModelUnits | None
    conversionFactor: str | None
    units: _Collection[UnitDefinition] = _Collection()
    functions: _Collection[Function] = _Collection()
    compartments: _Collection[Compartment] = _Collection()
    species: _Collection[Species] = _Collection()
    parameters: _Collection[Parameter] = _Collection()
    assignments: _Collection[InitialAssignment] = _Collection()
    rules: _Collection[AssignmentRule] = _Collection()
    rate_rules: _Collection[RateRule] = _Collection()
    algebraic_rules: _Collection[AlgebraicRule] = _Collection()
    reactions: _Collection[Reaction] = _Collection()
    events: _Collection[Event] = _Collection()
    constraints: _Collection[Constraint] = _Collection()
    # comp
    external_model_definitions: _Collection[ExternalModelDefinition] = _Collection()
    model_definitions: _Collection[ModelDefinition] = _Collection()
    submodels: _Collection[Submodel] = _Collection()
    ports: _Collection[Port] = _Collection()
    replaced_elements: _Collection[ReplacedElement] = _Collection()
    deletions: _Collection[Deletion] = _Collection()
    # fbc
    #: `fbc:strict` of the model, `None` keeps today's default of writing it
    #: `False` when the model declares fbc, and unset otherwise (see
    #: `Document._create_sbml`). It is a scalar in `_keys` (not `list`-typed), so
    #: `merge_definitions` overwrites it with the value of the last model that
    #: sets it, like `conversionFactor` and every other scalar field.
    strict: bool | None
    user_defined_constraints: _Collection[UserDefinedConstraint] = _Collection()
    objectives: _Collection[Objective] = _Collection()
    gene_products: _Collection[GeneProduct] = _Collection()
    # layout
    layouts: _OptionalCollection[Layout] = _OptionalCollection()
    parsed: bool

    # Species has the same singular and plural. Sbase already defines port.
    unit = _Alias(units)
    function = _Alias(functions)
    compartment = _Alias(compartments)
    parameter = _Alias(parameters)
    assignment = _Alias(assignments)
    rule = _Alias(rules)
    rate_rule = _Alias(rate_rules)
    algebraic_rule = _Alias(algebraic_rules)
    reaction = _Alias(reactions)
    event = _Alias(events)
    constraint = _Alias(constraints)
    external_model_definition = _Alias(external_model_definitions)
    model_definition = _Alias(model_definitions)
    submodel = _Alias(submodels)
    replaced_element = _Alias(replaced_elements)
    deletion = _Alias(deletions)
    user_defined_constraint = _Alias(user_defined_constraints)
    objective = _Alias(objectives)
    gene_product = _Alias(gene_products)

    #: field name -> merge kind read by `merge_definitions` to decide whether a
    #: field of two models is concatenated (`list`) or overwritten (`None`).
    #: Derived from the annotations above by `_derive_model_keys`, called once
    #: right after this class is defined, once every field annotation this
    #: class references is itself defined; see the comment there.
    _keys: ClassVar[dict[str, Any]] = {}

    _supported_packages: ClassVar[set[str]] = {
        Package.COMP,
        Package.COMP_V1,
        Package.DISTRIB,
        Package.DISTRIB_V1,
        Package.FBC,
        Package.FBC_V2,
        Package.FBC_V3,
    }

    #: field name -> why this kind of model does not support it, checked by
    #: `_check_fields`. Empty for the model of a document, which supports
    #: every field it declares; `ModelDefinition` fills it with the fields
    #: which have no place on a `<comp:modelDefinition>`.
    _unsupported_fields: ClassVar[dict[str, str]] = {}

    def _history_dates(
        self, set_timestamps: bool = True
    ) -> tuple[str | None, list[str]]:
        """Resolve this model's dates without mutating its history."""
        return _history_dates(
            self.creators, self.created, self.modified, set_timestamps
        )

    def __init__(
        self,
        sid: str,
        name: str | None = None,
        sboTerm: str | None = None,
        metaId: str | None = None,
        annotations: OptionalAnnotationsType = None,
        notes: str | Notes | None = None,
        keyValuePairs: list[KeyValuePair] | None = None,
        packages: list[Package] | None = None,
        creators: list[Creator] | None = None,
        model_units: ModelUnits | None = None,
        conversionFactor: str | Parameter | None = None,
        units: type[Units] | list[UnitDefinition] | Mapping[str, str] | None = None,
        objects: Iterable[Sbase] | None = None,
        external_model_definitions: list[ExternalModelDefinition] | None = None,
        model_definitions: list[ModelDefinition] | None = None,
        submodels: list[Submodel] | None = None,
        functions: list[Function] | None = None,
        compartments: list[Compartment] | None = None,
        species: list[Species] | None = None,
        parameters: list[Parameter] | None = None,
        assignments: list[InitialAssignment] | None = None,
        rules: list[AssignmentRule] | None = None,
        rate_rules: list[RateRule] | None = None,
        algebraic_rules: list[AlgebraicRule] | None = None,
        reactions: list[Reaction] | None = None,
        events: list[Event] | None = None,
        constraints: list[Constraint] | None = None,
        ports: list[Port] | None = None,
        replaced_elements: list[ReplacedElement] | None = None,
        deletions: list[Deletion] | None = None,
        strict: bool | None = None,
        user_defined_constraints: list[UserDefinedConstraint] | None = None,
        objectives: list[Objective] | None = None,
        gene_products: list[GeneProduct] | None = None,
        layouts: list[Layout] | None = None,
        *,
        created: str | None = None,
        modified: list[str] | None = None,
    ):
        """Construct a model with optional editable history.

        With creators and no explicit dates, both timestamps default to the
        write time. Pass W3CDTF strings for a fixed history or an empty
        modified list to omit timestamps when no creation date is supplied.
        """
        super().__init__(
            sid=sid,
            name=name,
            sboTerm=sboTerm,
            metaId=metaId,
            annotations=annotations,
            notes=notes,
            keyValuePairs=keyValuePairs,
        )

        self.packages = self.check_packages(packages)

        self.creators = list(creators) if creators else []
        self.created = created
        self.modified = list(modified) if modified is not None else None
        self.model_units = model_units
        self.conversionFactor = _sid_ref(conversionFactor)
        self.units = Model._normalize_units(units)
        self.functions = functions
        self.compartments = compartments
        self.species = species
        self.parameters = parameters
        self.assignments = assignments
        self.rules = rules
        self.rate_rules = rate_rules
        self.algebraic_rules = algebraic_rules
        self.reactions = reactions
        self.events = events
        self.constraints = constraints
        self.external_model_definitions = external_model_definitions
        self.model_definitions = model_definitions
        self.submodels = submodels
        self.ports = ports
        self.replaced_elements = replaced_elements
        self.deletions = deletions
        self.strict = strict
        self.user_defined_constraints = user_defined_constraints
        self.objectives = objectives
        self.gene_products = gene_products
        self.layouts = layouts

        #: `True` when the model was created by `sbmlutils.parser`, which
        #: suppresses the authoring hints when it is written back out
        self.parsed = False
        self._reader_backend: Literal["rust", "libsbml", "mixed"] | None = None
        self._reader_fallbacks: tuple[str, ...] = ()
        # The factory returns a Model, so retain metadata owned by the
        # surrounding SBML document separately from model-level annotations.
        self._document_meta_id: str | None = None
        self._document_annotation: str | None = None
        self._document_sbo: str | None = None
        self._preservation_diagnostics: tuple[ConstructionDiagnostic, ...] = ()

        if objects is not None:
            self._add_objects(objects)

        self._check_fields()
        self._freeze()  # no new attributes after this point

    def _collections(self) -> Iterator[SIdList[Any]]:
        """Iterate direct, nonempty collections without entering child scopes."""
        for group in vars(self).values():
            if isinstance(group, SIdList) and group:
                yield group

    def _ipython_key_completions_(self) -> list[str]:
        """Offer current keys when completing bracket access in IPython."""
        return sorted(
            {sid for group in self._collections() for sid in group._entries()}
        )

    def get(self, sid: str) -> Sbase | None:
        """Return the unique direct element with this SId, or None if absent.

        Look up ambiguous IDs on their collection instead. Model definitions
        have their own scope, as do local parameters within kinetic laws.
        """
        match = None
        for group in self._collections():
            element = group.get(sid)
            if element is not None:
                if match is not None:
                    raise ValueError(
                        f"Ambiguous SId '{sid}' in model '{self.sid}'. "
                        "Look it up on a specific collection."
                    )
                match = element
        return match

    def __contains__(self, sid: object) -> bool:
        """Check if a direct element has this SId."""
        return isinstance(sid, str) and any(
            sid in group for group in self._collections()
        )

    def __getitem__(self, sid: str) -> Sbase:
        """Look up a direct element by SId, raising KeyError if absent."""
        if not isinstance(sid, str):
            raise TypeError("Model lookup requires an SId string.")
        element = self.get(sid)
        if element is None:
            raise KeyError(sid)
        return element

    @property
    def reader_backend(self) -> Literal["rust", "libsbml", "mixed"] | None:
        """Reader used by sbml_to_model, or None for a new definition."""
        return self._reader_backend

    @property
    def reader_fallbacks(self) -> tuple[str, ...]:
        """Reasons for delegating this read to libSBML."""
        return self._reader_fallbacks

    @property
    def preservation_diagnostics(self) -> tuple[ConstructionDiagnostic, ...]:
        """Known source content losses reported by the parser, if any."""
        return self._preservation_diagnostics + tuple(
            finding
            for definition in self.model_definitions
            for finding in definition.preservation_diagnostics
        )

    @overload
    def add(self) -> tuple[()]: ...

    @overload
    def add[T: Sbase](self, obj: T, /) -> T: ...

    @overload
    def add(
        self, first: Sbase, second: Sbase, /, *others: Sbase
    ) -> tuple[Sbase, ...]: ...

    def add(self, *objects: Sbase) -> Sbase | tuple[Sbase, ...]:
        """Add elements to their collections by type, in argument order.

        Add one element to get that same object back, for example
        `cell = model.add(Compartment("cell", 1.0))`. With multiple elements
        the return value is the tuple of inputs. Use `model.add(*items)` for
        an iterable. Unsupported elements reject the entire batch.
        """
        self._add_objects(objects)
        return objects[0] if len(objects) == 1 else objects

    def _add_objects(self, objects: Iterable[Sbase]) -> None:
        """Resolve every destination before modifying any collection."""
        pending: list[tuple[str, Sbase]] = []
        for obj in objects:
            field = _OBJECT_FIELDS.get(type(obj))
            if field is None:
                # A custom subclass belongs in the collection of its nearest
                # supported base, for example ExchangeReaction in reactions.
                for base in type(obj).__mro__[1:]:
                    if base in _OBJECT_FIELDS:
                        field = _OBJECT_FIELDS[base]
                        break
            if field is None:
                raise ValueError(
                    f"'{type(obj).__name__}' in the objects of model "
                    f"'{self.sid}' has no field on 'Model': '{obj}'"
                )
            if field in self._unsupported_fields:
                raise ValueError(
                    f"'{field}' is not supported on {type(self).__name__} "
                    f"'{self.sid}': {self._unsupported_fields[field]}"
                )
            pending.append((field, obj))

        for field, obj in pending:
            if field == "layouts" and self.layouts is None:
                self.layouts = []
            getattr(self, field).append(obj)

    @staticmethod
    def _normalize_units(
        units: type[Units] | list[UnitDefinition] | Mapping[str, str] | None,
    ) -> list[UnitDefinition]:
        """Accept reusable units, a mapping of IDs to expressions or a list."""
        if units is None:
            return []
        if isinstance(units, list):
            return units
        if isinstance(units, Mapping):
            if not all(
                isinstance(sid, str) and isinstance(expr, str)
                for sid, expr in units.items()
            ):
                raise TypeError(
                    "A unit mapping must map SId strings to expression strings."
                )
            return [UnitDefinition(sid, expr) for sid, expr in units.items()]

        udefs: list[UnitDefinition] = []
        base_kinds: set[tuple[str | None, int]] = set()
        for uid, definition in units.attributes():
            if isinstance(definition, str):
                udefs.append(UnitDefinition(sid=uid, definition=definition))
            elif isinstance(definition, UnitDefinition):
                # litre/liter and metre/meter are aliases of the same SBML kind.
                if definition.units is None and isinstance(definition.definition, int):
                    key = (definition.sid, definition.definition)
                    if key in base_kinds:
                        continue
                    base_kinds.add(key)
                udefs.append(definition)
            else:
                raise ValueError(
                    f"Units attributes must be a unit string or UnitDefinition, "
                    f"but '{type(definition)}' for '{definition}'."
                )
        return udefs

    def create_sbml(self, doc: libsbml.SBMLDocument) -> libsbml.Model:
        """Create Model.

        To create the complete SBMLDocument with the model use:

          doc = Document(model=model).create_sbml()

        Args:
            doc: the libsbml.SBMLDocument the model is created on. A
                `ModelDefinition` is created on the comp plugin of the
                document as well, which is what it inherits this from

        Returns:
            the created and filled libsbml.Model

        Raises:
            ValueError: if `doc` is not a libsbml.SBMLDocument. A model
                definition used to be created in the `libsbml.Model` it
                belonged to, and a caller which still passes one would
                otherwise reach the comp plugin of that model and fail with
                an `AttributeError` about `createModelDefinition`
        """
        if not isinstance(doc, libsbml.SBMLDocument):
            raise ValueError(
                f"`{type(self).__name__}.create_sbml` takes the "
                f"libsbml.SBMLDocument the model is created on, but got a "
                f"'{type(doc).__name__}'. A model definition is created on "
                f"the document next to the model of the document, and is "
                f"written by putting it in the `model_definitions` of a "
                f"`Model`."
            )
        with collect_replacement_lists():
            if self.parsed:
                with Sbase.no_authoring_hints():
                    return self._create_sbml(doc)
            return self._create_sbml(doc)

    def _create_sbml(self, doc: libsbml.SBMLDocument) -> libsbml.Model:
        """Create the libsbml.Model of this model on the document and fill it.

        Args:
            doc: the libsbml.SBMLDocument the model is created on

        Returns:
            the created and filled libsbml.Model
        """
        model: libsbml.Model = doc.createModel()
        self._fill_sbml(model)
        return model

    def _fill_sbml(self, model: libsbml.Model) -> None:
        """Write the content of this model into the libsbml model created for it.

        Filling a libsbml model is separated from creating it, because the two
        kinds of model the factory writes are created differently but hold the
        same content: the model of a document is created on the document with
        `createModel`, a `ModelDefinition` is created on the comp plugin of the
        document, and both are filled from here.

        **Everything created here is handed the model it is created in.** An
        element writer must not reach for its model itself: libsbml answers
        `getModel()` of an element inside a `<comp:modelDefinition>` with the
        model of the *document*, not with the model definition the element
        belongs to (measured with libsbml 5.21.2). Math parsed against that
        model resolves the ids of the wrong model, silently: a `time`
        parameter of the model definition is written as the SBML csymbol, and
        the document validates. So a new element type which creates something
        of its own passes the model on, as `Reaction` does to its
        `KineticLaw`, `Uncertainty` to its children, `Objective` to its flux
        objectives and `UserDefinedConstraint` to its components.

        **The model is a required argument** of every writer which parses
        math against it or creates something in it, `LocalParameter`,
        `KineticLaw`, `FluxObjective`, `UserDefinedConstraintComponent` and
        the children of an `Uncertainty` included, so that no writer falls
        back to the lookup. **`model=None` has one meaning**, *written
        without a model*, for `KeyValuePair` and `Sbase.create_port`, which
        need the model only to create the `<comp:listOfPorts>` a port lives
        in: the element has nowhere to put a port and the port is reported,
        see `Sbase._port_loss`. `_UncertChild._set_fields` hands `None` down
        to `Sbase._set_fields` for that reason, which is what keeps a child
        of an uncertainty from writing a port.

        Args:
            model: the created libsbml.Model, or the libsbml.ModelDefinition
                created for a `ModelDefinition`, which subclasses it

        Raises:
            ValueError: if a field this kind of model does not support is set
        """
        self._check_fields()
        self._set_fields(model, model)

        # history
        if self.creators or self.created is not None or self.modified:
            set_model_history(
                model, self.creators, created=self.created, modified=self.modified
            )

        # conversion factor
        if self.conversionFactor is not None:
            check(
                model.setConversionFactor(self.conversionFactor),
                f"Set conversionFactor on model '{self.sid}'",
            )

        # units
        for udef in self.units:
            udef.create_sbml(model=model)

        # model units
        if self.model_units:
            ModelUnits.set_model_units(model, self.model_units)

        # the two document level lists of comp: a `<comp:externalModelDefinition>`
        # and a `<comp:modelDefinition>` are children of the `<sbml>` element,
        # not of the `<model>`, so they are created on the document rather
        # than in the model, which is why they are not in the loop below. They
        # are created before the content of the model, as they were when they
        # were the first two keys of it: a `Submodel` of the model
        # instantiates them by `modelRef`. A `ModelDefinition` supports
        # neither of them, see its class docstring, so both lists are empty
        # for one and only the model of the document writes them.
        # an external model definition resolves the document from the model
        # it is given, a model definition is created on the document itself
        create_objects(
            model,
            obj_iter=self.external_model_definitions,
            key="external_model_definitions",
        )
        for model_definition in self.model_definitions:
            _create_object(model_definition, model.getSBMLDocument())

        # lists ofs
        self._create_lists(
            model,
            [
                "submodels",
                "functions",
                "parameters",
                "compartments",
                "species",
                "gene_products",
                "reactions",
            ],
        )
        # the rules and initial assignments check their variables against
        # the ids of the model, which are indexed once for all of them
        rule_lists = ["assignments", "rules", "rate_rules", "algebraic_rules"]
        if any(getattr(self, attr) for attr in rule_lists):
            with _ModelSymbols.indexed(model):
                self._create_lists(model, rule_lists)
        self._create_lists(
            model,
            [
                "events",
                "constraints",
                "ports",
                "replaced_elements",
                "deletions",
                "user_defined_constraints",
                "objectives",
                "layouts",
            ],
        )

        # after everything which can change a value was created
        _warn_never_changed(model)

    def _create_lists(self, model: libsbml.Model, attrs: list[str]) -> None:
        """Create the elements of the lists of this model, in the given order.

        Args:
            model: the created libsbml.Model the elements are created in
            attrs: the names of the lists, e.g. `parameters`
        """
        for attr in attrs:
            objects = getattr(self, attr)
            if objects:
                create_objects(model, obj_iter=objects, key=attr)

    def get_sbml(self, *, sbml_version: int = SBML_VERSION) -> str:
        """Serialize this definition using the same native writer as create_model."""
        document = Document(model=self, sbml_version=sbml_version)
        if session := current_session():
            from sbmlutils._native.writer import try_xml

            with annotator.collect_resource_losses(), collect_authoring_hints():
                xml = try_xml(session, document)
            if xml is not None:
                session.writes += 1
                return xml
        return document.get_sbml()

    def _validation_document(
        self, filepath: Path | None, sbml_version: int
    ) -> libsbml.SBMLDocument:
        """Build a snapshot with the intended base URI for comp dependencies."""
        doc = Document(model=self, sbml_version=sbml_version).create_sbml()
        if filepath is not None:
            doc.setLocationURI(f"file:{filepath.resolve()}")
        return doc

    def watch(self, *, open_browser: bool = True) -> ModelWatch:
        """Watch this model in a local SBML4Humans report.

        The report refreshes as the definition changes. Keep Python running
        and use a context manager or call `close()` on the returned handle
        to stop serving. Pass `open_browser=False` to open its `url` manually.
        """
        return ModelWatch(self, open_browser=open_browser)

    def plot(
        self,
        validation_options: ValidationOptions | None = None,
        *,
        filepath: Path | None = None,
        sbml_version: int = SBML_VERSION,
        max_bytes: int | None = None,
        allow_external_models: bool = True,
        console: Console | None = None,
        interactive: bool = False,
        limit: int = 8,
    ) -> ValidationResult:
        """Plot the reaction network and validate this definition in memory.

        Args:
            validation_options: Backend and consistency checks for validation.
            filepath: Intended parent location for relative comp sources.
            sbml_version: Level 3 version shared by the hierarchy.
            max_bytes: Decompressed external dependency limit in Rust.
            allow_external_models: Set to False to reject external references.
            console: Rich output destination, by default the package console.
            interactive: Prompt for finding numbers and page navigation.
            limit: Maximum rows per element type and findings per page.

        Returns:
            All validation findings for this snapshot.
        """
        from sbmlutils.plot import plot_model

        if not has_libsbml():
            return plot_model(
                Document(self, sbml_version=sbml_version).get_sbml(),
                validation_options,
                filepath=filepath,
                max_bytes=max_bytes,
                allow_external_models=allow_external_models,
                console=console,
                interactive=interactive,
                limit=limit,
            )
        doc = self._validation_document(filepath, sbml_version)
        return plot_model(
            doc,
            validation_options,
            max_bytes=max_bytes,
            allow_external_models=allow_external_models,
            console=console,
            interactive=interactive,
            limit=limit,
        )

    def validate(
        self,
        validation_options: ValidationOptions | None = None,
        *,
        filepath: Path | None = None,
        sbml_version: int = SBML_VERSION,
        max_bytes: int | None = None,
        allow_external_models: bool = True,
    ) -> ValidationResult:
        """Validate a fresh Level 3 document without writing a file.

        Args:
            validation_options: Select checks and the validation backend.
            filepath: Intended location of the parent document. Relative comp
                sources resolve from its directory. The file need not exist.
            sbml_version: Level 3 version shared by the hierarchy.
            max_bytes: Limit on decompressed external dependency bytes in Rust.
            allow_external_models: Set to False to reject external references
                before resolving any dependencies.

        Returns:
            Findings for this document. Construction errors can still raise
            before validation starts.
        """
        if not has_libsbml():
            from sbmlutils.io import validate_sbml

            return validate_sbml(
                Document(self, sbml_version=sbml_version).get_sbml(),
                validation_options,
                title=self.sid,
                filepath=filepath,
                max_bytes=max_bytes,
                allow_external_models=allow_external_models,
            )
        doc = self._validation_document(filepath, sbml_version)
        return validate_doc(
            doc,
            validation_options=validation_options,
            title=self.sid,
            max_bytes=max_bytes,
            allow_external_models=allow_external_models,
        )

    def check_packages(self, packages: list[Package] | None) -> list[Package]:
        """Check that all provided packages are supported.

        Args:
            packages: the packages of the model definition, in any order

        Returns:
            the packages, normalized to their version and in the canonical
            order of `packages_in_canonical_order`

        Raises:
            ValueError: if a package is not a `Package`, given twice, or not
                supported
        """
        if packages is None:
            packages = []
        packages_set: set[Package] = set(packages)
        for p in packages_set:
            if not isinstance(p, Package):
                msg = (
                    f"Packages must be provided as `Package`, but package "
                    f"`{p}` is `{type(p)}`."
                )
                logger.error(msg)
                raise ValueError(msg)

        # normalize package versions
        if Package.COMP in packages_set:
            packages_set.remove(Package.COMP)
            packages_set.add(Package.COMP_V1)

        if Package.FBC in packages_set:
            packages_set.remove(Package.FBC)
            packages_set.add(Package.FBC_V3)

        if Package.DISTRIB in packages_set:
            packages_set.remove(Package.DISTRIB)
            packages_set.add(Package.DISTRIB_V1)

        if len(packages_set) < len(packages):
            raise ValueError(f"Duplicate packages in `{packages}`.")

        for p in packages_set:
            if not isinstance(p, str):
                raise ValueError(
                    f"Packages must be provided as `Package`, but type `{type(p)}` "
                    f"for package `{p}`."
                )
            if p not in self._supported_packages:
                raise ValueError(
                    f"Supported packages are: '{self._supported_packages}', "
                    f"but package '{p}' found."
                )

        return packages_in_canonical_order(packages_set)

    def _check_fields(self) -> None:
        """Check that no field this kind of model does not support is set.

        Checked when the model is constructed and again when it is written,
        since the lists of a model are commonly populated by assignment after
        it was constructed, which the constructor cannot see.

        Raises:
            ValueError: if a field of `_unsupported_fields` is set
        """
        for field, reason in self._unsupported_fields.items():
            if getattr(self, field, None):
                raise ValueError(
                    f"'{field}' is not supported on "
                    f"{type(self).__name__} '{self.sid}': {reason}"
                )

    def _required_packages(self, level: int, version: int) -> set[Package]:
        """Determine the packages the content of this model requires.

        The model of a document declares the packages of the document itself,
        but a model definition has no way to declare one: a package is
        declared on the `<sbml>` element. So the document reads off the
        content of its model and of its model definitions which packages they
        need, see `Document._create_sbml`. The model definitions of this
        model are part of its content and of the one walk which answers, see
        `_scan`.

        Args:
            level: the SBML level of the document being written
            version: the SBML version of the document being written

        Returns:
            the packages the content of this model requires, at the version
            the factory writes
        """
        return _scan(self, level, version).packages

    def _model_packages(self) -> set[Package]:
        """Packages required by fields and lists on the model itself."""
        packages: set[Package] = set()
        if (
            self.submodels
            or self.ports
            or self.replaced_elements
            or self.deletions
            or self.model_definitions
            or self.external_model_definitions
        ):
            packages.add(Package.COMP_V1)

        # `fbc:strict` is an attribute of the fbc plugin of the model, so a
        # model which says anything about strictness engages fbc, `False`
        # included: that is a claim of its own, and a model which makes
        # neither claim leaves `strict` at `None`. A model definition counts
        # alike, it writes `fbc:strict` as the model of the document does, see
        # `ModelDefinition._create_sbml`.
        if (
            self.strict is not None
            or self.gene_products
            or self.objectives
            or self.user_defined_constraints
        ):
            packages.add(Package.FBC_V3)

        return packages

    @staticmethod
    def merge_definitions(models: Model | Iterable[Model]) -> Model:
        """Merge information from multiple models into a single model.

        Model notes and lists are concatenated in input order. Creators and unit
        definitions are collected and deduplicated, and every other attribute
        is taken from the last model which sets it.

        Args:
            models: the models to merge; a single Model is returned unchanged

        Returns:
            the merged model

        Raises:
            ValueError: if no models are provided, a model is a ModelDefinition,
                or two definitions give the same unit ID different factors
        """
        if isinstance(models, Model):
            _check_document_model(models)
            return models
        models = list(models)
        if not models:
            raise ValueError("No models are provided.")
        model = Model("template")
        # units are collected over all models and deduplicated by their id, so
        # that two models which define the same unit do not write it twice
        udefs: dict[str, UnitDefinition] = {}
        owners: dict[str, str | None] = {}
        creators: dict[Creator, Any] = {}  # using a dict to keep order of insertion
        for m2 in models:
            _check_document_model(m2)
            for key, value in m2.__getstate__().items():
                if key == "_preservation_diagnostics":
                    model._preservation_diagnostics += value
                    continue
                if value is None:
                    continue
                if key == "_list_metadata":
                    for tag, metadata in value.items():
                        if tag in model.list_metadata:
                            raise ValueError(
                                f"Conflicting metadata for '{tag}' in merged models."
                            )
                        model.list_metadata[tag] = deepcopy(metadata)
                    continue
                if key == "_reader_backend":
                    if model._reader_backend is None:
                        model._reader_backend = value
                    elif model._reader_backend != value:
                        model._reader_backend = "mixed"
                    continue
                if key == "_reader_fallbacks":
                    model._reader_fallbacks += value
                    continue
                if key == "notes":
                    continue
                if key == "model_units":
                    if model.model_units is None:
                        model.model_units = ModelUnits()
                    for dimension, unit in vars(value).items():
                        if unit is not None:
                            setattr(model.model_units, dimension, deepcopy(unit))
                    continue
                kind = m2._keys.get(key, None)
                # lists of higher modules are extended
                if kind in [list, tuple]:
                    # create new list
                    if not hasattr(model, key) or getattr(model, key) is None:
                        setattr(model, key, [])
                    # now add elements by copy
                    if getattr(model, key):
                        if value:
                            getattr(model, key).extend(deepcopy(value))
                    else:
                        if value:
                            setattr(model, key, deepcopy(value))

                # units are collected and merged at the end; they are copied
                # like every other merged list, so that the merged model and
                # the model it was merged from do not share one object
                elif key == "units":
                    for udef in m2.units:
                        if not udef.sid:
                            continue
                        prior = udefs.get(udef.sid)
                        if prior is not None and _unit_signature(
                            prior
                        ) != _unit_signature(udef):
                            raise ValueError(
                                f"Conflicting unit '{udef.sid}' in models "
                                f"'{owners[udef.sid]}' and '{m2.sid}'."
                            )
                        udefs[udef.sid] = deepcopy(udef)
                        owners[udef.sid] = m2.sid
                elif key == "creators":
                    if m2.creators:
                        for c in m2.creators:
                            creators[c] = None
                # Explicit scalar values, including False, override earlier ones.
                else:
                    setattr(model, key, value)

        model.notes = merge_notes(*(m.notes for m in models))
        model.units = list(udefs.values())
        model.creators = list(creators)

        return model

    # Compatibility with the original factory API.
    merge_models = merge_definitions


class ModelDefinition(Model):
    """A comp model definition: a complete model of its own inside a document.

    A `<comp:modelDefinition>` lives in the document next to its main model
    and is instantiated by the `Submodel`s which name it in their `modelRef`.
    In libsbml `ModelDefinition` subclasses `Model`, and so does this class:
    the same code writes every element of it, its unit definitions, its model
    units and its model history included. It is created on the comp plugin of
    the document rather than with `createModel`, which is the only thing that
    differs, see `_create_sbml`.

    What a model definition does not take, decided by what libsbml 5.22.0
    accepts on a `<comp:modelDefinition>` and writes for it:

    - `packages`: a package is declared on the `<sbml>` element, which is the
      document, and comp gives a model definition no place to declare one.
      Rejected. The document declares what the content of its model
      definitions needs, see `Model._required_packages`.
    - `model_definitions` and `external_model_definitions`: both are children
      of the `<sbml>` element as well, and the `CompModelPlugin` of a model
      definition has neither `createModelDefinition` nor
      `createExternalModelDefinition`, so comp does not nest them at all.
      Rejected.

    `strict` is written on it as on the model of the document: its value,
    `fbc:strict="false"` when it states none and the document declares fbc.
    libsbml before 5.22.0 wrote the attribute twice on a
    `<comp:modelDefinition>`, which made the document unreadable
    (sbmlteam/libsbml#495).

    Everything else a `Model` holds is written into it: the comp constructs
    of a model definition (`submodels`, `ports`, `replaced_elements`,
    `deletions`), the fbc ones (`gene_products`, `objectives`,
    `user_defined_constraints`, the charge and the chemical formula of a
    species, the flux bounds and the gene product association of a reaction,
    key-value pairs), the distrib `uncertainties` of any of its elements and
    a `layouts` list, all through the plugins libsbml attaches to a model
    definition as it does to the model of a document.

    A model definition is a model *in* a document, not the model *of* it: it
    is written by putting it in the `model_definitions` of a `Model` and
    writing that model. Handing one to `create_model`, to `Document` or to
    `get_sbml` is refused, since the document it would write has a
    `<comp:modelDefinition>` and no `<model>` at all.
    """

    _unsupported_fields: ClassVar[dict[str, str]] = {
        "packages": (
            "the packages of a document are declared on its <sbml> element, "
            "which is written from the packages of its model; the document "
            "declares what the content of a model definition needs"
        ),
        "model_definitions": (
            "comp does not nest model definitions, a <comp:modelDefinition> "
            "is a child of the <sbml> element; use the model definitions of "
            "the model of the document"
        ),
        "external_model_definitions": (
            "a <comp:externalModelDefinition> is a child of the <sbml> "
            "element; use the external model definitions of the model of the "
            "document"
        ),
    }

    def _create_sbml(self, doc: libsbml.SBMLDocument) -> libsbml.ModelDefinition:
        """Create the libsbml.ModelDefinition on the document and fill it.

        Args:
            doc: the libsbml.SBMLDocument the model definition is created on

        Returns:
            the created and filled libsbml.ModelDefinition

        Raises:
            ValueError: if a field a model definition does not support is set,
                or if the document does not declare the comp package
        """
        # checked before anything is created, so that a model definition
        # which is rejected leaves no empty `<comp:modelDefinition>` behind
        self._check_fields()
        doc_comp: libsbml.CompSBMLDocumentPlugin = _comp_plugin(
            doc, f"The model definition '{self.sid}'"
        )
        model_definition: libsbml.ModelDefinition = doc_comp.createModelDefinition()
        self._fill_sbml(model_definition)
        if doc.isPackageEnabled("fbc"):
            # as on the model of the document, see `Document._create_sbml`
            fbc_plugin: libsbml.FbcModelPlugin = model_definition.getPlugin("fbc")
            strict = self.strict if self.strict is not None else False
            check(
                fbc_plugin.setStrict(strict),
                f"Set fbc:strict on model definition '{self.sid}'",
            )
        return model_definition


def _model_field_kind(annotation: object) -> type | None:
    """Classify a resolved `Model` field annotation as list-valued or scalar.

    `merge_definitions` concatenates a `list`-valued field of the merged models
    and overwrites every other field with the value of the last model that
    sets it. An annotation is list-valued when it is, once a `type` alias is
    resolved to its value and `| None` / `Optional[...]` is stripped, the bare
    `list`, a subscripted `list[X]`, `_Collection[X]` or `Sequence[X]`. `Model.annotations`
    is declared `AnnotationsType` (`Sequence[AnnotationType]`, see its
    definition in `sbmlutils.factory._core`), not `list[...]`, because it accepts any
    sequence but `Sbase.__init__` always stores it as a list, so `Sequence` is
    classified the same as `list` here.

    Args:
        annotation: a fully resolved field annotation, as returned by
            `typing.get_type_hints`, not the raw annotation string
            `from __future__ import annotations` leaves in `__annotations__`

    Returns:
        `list` for a list-valued annotation, `None` for a scalar one

    Raises:
        TypeError: if `annotation` is a shape this function does not
            recognize (a union of more than one non-`None` member, or a
            generic other than `list`/`Sequence`), so a field with an
            annotation shape nobody has taught this function about fails
            loudly at import instead of silently being classified as scalar
    """
    if isinstance(annotation, TypeAliasType):
        # `typing.get_type_hints` leaves a `type` alias unresolved, and its
        # origin is `None`, which would classify every alias as a scalar
        return _model_field_kind(annotation.__value__)
    origin = get_origin(annotation)
    if origin is Union or origin is UnionType:
        members = [arg for arg in get_args(annotation) if arg is not type(None)]
        if len(members) != 1:
            raise TypeError(
                f"Cannot classify Model field annotation {annotation!r}: a "
                f"union must have exactly one non-None member."
            )
        return _model_field_kind(members[0])
    if annotation is list or origin in (
        list,
        Sequence,
        _Collection,
        _OptionalCollection,
    ):
        return list
    if origin is None:
        # a plain, non-generic annotation (str, bool, Any, or a class): scalar
        return None
    raise TypeError(
        f"Cannot classify Model field annotation {annotation!r}: unsupported "
        f"generic origin {origin!r}."
    )


def _derive_model_keys() -> tuple[dict[str, Any], dict[type, str]]:
    """Derive merge behavior and object destinations from Model annotations.

    Called once, as a module-level statement after the `Model` class body,
    rather than during it: `from __future__ import annotations` turns every
    annotation in this module into a string, and `typing.get_type_hints`
    resolves each of `Model`'s forward references (`Species`, `Reaction`, ...)
    by looking them up in the namespace of this module, which imports the
    elements at its top. One of those forward references is
    `ModelDefinition`, which subclasses `Model` and is therefore defined
    between the class body and this call, so they cannot be resolved while
    `Model`'s own class body is still executing. A `type` alias the fields
    use is left unresolved by `typing.get_type_hints`, `_model_field_kind`
    evaluates its value, lazily and in the namespace of the module which
    defines it.

    Every field `Model` declares in its own class body (not one inherited
    from `Sbase` or `FrozenClass`) is classified by `_model_field_kind`;
    `ClassVar`s and private names (`_keys` itself, `_supported_packages`) are
    not fields and are excluded.

    Two fields are `list`-typed on `Model` but forced to `None` here, because
    `merge_definitions` merges them itself in a dedicated branch, deduplicated,
    rather than through its generic list-extend branch:

    - `units`, deduplicated by unit id: marking it `list` would run the
      generic branch instead, which writes duplicate unit ids into the merged
      model.
    - `creators`, deduplicated by equality: marking it `list` would also run
      the generic branch instead, and `merge_definitions` then unconditionally
      overwrites `model.creators` with the (never populated) dedup dict after
      its main loop, discarding the generic branch's result and leaving the
      merged model with no creators at all.

    Returns:
        The merge kind for each field and the collection for each element type.

    Raises:
        TypeError: if a field annotation's shape is not recognized by
            `_model_field_kind`
    """
    own_annotations = inspect.get_annotations(Model)
    resolved = get_type_hints(Model)
    keys: dict[str, Any] = {}
    destinations: dict[type, str] = {}
    for name in own_annotations:
        if name.startswith("_"):
            continue
        hint = resolved[name]
        if get_origin(hint) is ClassVar:
            continue
        keys[name] = _model_field_kind(hint)
        if get_origin(hint) in (_Collection, _OptionalCollection):
            (element_type,) = get_args(hint)
            destinations[element_type] = name

    keys["units"] = None
    keys["creators"] = None
    return keys, destinations


Model._keys, _OBJECT_FIELDS = _derive_model_keys()


def _check_document_model(model: Model) -> None:
    """Only a main model can be written or merged as a document root."""
    if isinstance(model, ModelDefinition):
        raise ValueError(
            f"A ModelDefinition is not the model of a document: "
            f"'{model.sid}' cannot be written on its own, a "
            f"<comp:modelDefinition> lives next to the <model> of a "
            f"document. Put it in the `model_definitions` of a `Model` "
            f"and write that model."
        )


class Document(Sbase):
    """The SBML document a model is written into.

    `keyValuePairs` are not offered. fbc version 3 gives a
    `<fbc:keyValuePair>` to every `SBase`, but libsbml 5.21.2 attaches an
    `FbcSBMLDocumentPlugin` to the `<sbml>` element, which has no
    key-value-pair accessor at all: writing the pairs of a document failed
    with an `AttributeError` on the plugin, and a `<listOfKeyValuePairs>`
    written into the XML of an `<sbml>` element by hand is read without an
    error and is invisible afterwards.
    """

    _hint_name: ClassVar[bool] = False
    _hint_sbo_term: ClassVar[bool] = False

    def __init__(
        self,
        model: Model,
        sid: str | None = None,
        name: str | None = None,
        sboTerm: str | None = None,
        metaId: str | None = None,
        annotations: OptionalAnnotationsType = None,
        notes: str | Notes | None = None,
        sbml_level: int = SBML_LEVEL,
        sbml_version: int = SBML_VERSION,
    ):
        """Document constructor.

        Args:
            model: the model of the document
            sid: the id of the document
            name: the name of the document
            sboTerm: the SBO term of the document
            metaId: the meta id of the document
            annotations: the annotations of the document
            notes: the notes of the document
            sbml_level: the SBML level to write
            sbml_version: the SBML version to write

        Raises:
            ValueError: if the model is a `ModelDefinition`, which is a model
                of the document but not the model of the document
        """
        _check_document_model(model)
        self.model = model
        self.sid = sid
        self.name = name
        self.sboTerm = sboTerm if sboTerm is not None else model._document_sbo
        self.metaId = metaId if metaId is not None else model._document_meta_id
        self._annotation_extra = model._document_annotation
        self.annotations: list[AnnotationType] = (
            list(annotations) if annotations else []
        )
        # `Document` does not call `Sbase.__init__` (it has no sboTerm
        # handling and sets its own fields), so the notes normalization
        # `Sbase.__init__` otherwise applies is done here explicitly
        self.notes = Sbase._process_notes(notes)
        self.keyValuePairs = None
        self.sbml_level = sbml_level
        self.sbml_version = sbml_version
        self.doc: libsbml.SBMLDocument | None = None

        sbmlutils_notes = Sbase._process_notes(
            """
        Created with [https://github.com/matthiaskoenig/sbmlutils](https://github.com/matthiaskoenig/sbmlutils).
        [![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.5525390.svg)](https://doi.org/10.5281/zenodo.5525390)
        """
        )
        if sbmlutils_notes is None:
            raise RuntimeError("The attribution of the document has no content.")

        if self.notes is None:
            self.notes = sbmlutils_notes
        else:
            # both are already xhtml, appending the attribution as it is
            # would nest a body inside the notes; its content goes into their
            # body instead, which keeps an `<html>` root with its head
            self.notes = _append_to_xhtml_body(
                self.notes, _xhtml_body_content(sbmlutils_notes)
            )

    def create_sbml(self) -> libsbml.SBMLDocument:
        """Create the libsbml.SBMLDocument of the model.

        This writes a whole document, so a loss which one decision fixes for
        every element at once is reported once rather than once per element:
        an annotation resource which cannot be canonicalized, see
        `annotator.collect_resource_losses`, an attribute the document has no
        place for, see `collect_attribute_losses`, and content its fbc version
        cannot carry, see `collect_content_losses`. The authoring hints, a
        `name` or `sboTerm` which a hand written element should set, are
        grouped the same way, see `collect_authoring_hints`.

        Returns:
            the created libsbml.SBMLDocument
        """
        with (
            metaid_scope(self),
            annotator.collect_resource_losses(),
            collect_attribute_losses(),
            collect_content_losses(),
            collect_authoring_hints(),
        ):
            return self._create_sbml()

    def _create_sbml(self) -> libsbml.SBMLDocument:
        """Create the libsbml.SBMLDocument and all its objects.

        Returns:
            the created libsbml.SBMLDocument
        """
        logger.debug("Create SBML for model '%s'", self.model.sid)

        # the packages actually needed to write this model: whatever the
        # content of the model engages without the definition asking for it,
        # and whatever the content of a model definition of the document
        # needs, which is a model of its own but has no place to declare a
        # package, both read off by the one walk of the document, see
        # `_scan`. This must be decided before the namespace is built, since
        # libsbml cannot enable a package on the document after it exists.
        packages = list(self.model.packages)
        required: set[Package] = document_content(self).packages

        if Package.COMP_V1 in required and Package.COMP_V1 not in packages:
            packages.append(Package.COMP_V1)
        if Package.DISTRIB_V1 in required and Package.DISTRIB_V1 not in packages:
            packages.append(Package.DISTRIB_V1)
        if Package.FBC_V3 in required and not (
            Package.FBC_V2 in packages or Package.FBC_V3 in packages
        ):
            # the content only says that it needs fbc, so the version is the
            # one `Package.FBC` normalizes to; a document which already
            # declares a version of fbc keeps it
            packages.append(Package.FBC_V3)
        # in the canonical order, so that a model which engages a package
        # through its content declares it where a model which asks for it
        # declares it, see `packages_in_canonical_order`
        packages = packages_in_canonical_order(packages)

        # create core model
        sbmlns = libsbml.SBMLNamespaces(self.sbml_level, self.sbml_version)

        # add all the package; a package namespace can only be added to an
        # SBML L3 document, libsbml answers with
        # `LIBSBML_INVALID_ATTRIBUTE_VALUE` below it and the document is
        # written without the package
        declared: list[Package] = []
        for package in packages:
            name, package_version = _PACKAGE_NAMESPACES[package]
            if check(
                sbmlns.addPackageNamespace(name, package_version),
                f"Declare the package '{package.value}' on an "
                f"SBML L{self.sbml_level}V{self.sbml_version} document",
            ):
                declared.append(package)
        packages = declared

        self.doc = libsbml.SBMLDocument(sbmlns)
        self._set_fields(self.doc, None)

        # create model
        sbml_model: libsbml.Model = self.model.create_sbml(self.doc)

        if Package.COMP_V1 in packages:
            check(
                self.doc.setPackageRequired("comp", True),
                "Set comp:required on the document",
            )
        if (Package.FBC_V2 in packages) or (Package.FBC_V3 in packages):
            check(
                self.doc.setPackageRequired("fbc", False),
                "Set fbc:required on the document",
            )
            fbc_plugin: libsbml.FbcModelPlugin = sbml_model.getPlugin("fbc")
            # `Model.strict` is `None` for a model which never set it, which
            # keeps today's default of writing `fbc:strict="false"`, see the
            # field's docstring in `Model`
            strict = self.model.strict if self.model.strict is not None else False
            check(
                fbc_plugin.setStrict(strict),
                f"Set fbc:strict on model '{self.model.sid}'",
            )
        if Package.DISTRIB_V1 in packages:
            check(
                self.doc.setPackageRequired("distrib", True),
                "Set distrib:required on the document",
            )

        return self.doc

    def get_sbml(self) -> str:
        """Return SBML string of the model.

        :return: SBML string
        """
        if self.doc is None:
            if not has_libsbml() and (session := current_session()):
                from sbmlutils._native.writer import try_xml

                xml = try_xml(session, self)
                if xml is not None:
                    session.writes += 1
                    return xml
            self.create_sbml()
        return str(libsbml.writeSBMLToString(self.doc))


@dataclass
class FactoryResult:
    """Model creation output, with construction findings and final validation.

    ``diagnostics`` describes reported losses and implicit parameter creation,
    even when serialized-document validation was skipped.
    """

    model: Model
    sbml_path: Path
    antimony_path: Path | None = None
    markdown_path: Path | None = None
    validation: ValidationResult | None = None
    diagnostics: tuple[ConstructionDiagnostic, ...] = ()
    preservation_diagnostics: tuple[ConstructionDiagnostic, ...] = ()
    report_path: Path | None = None
    writer_backend: Literal["rust", "libsbml"] | None = None
    writer_fallbacks: tuple[str, ...] = ()


def _write_model(
    m: Model,
    filepath: Path,
    sbml_level: int,
    sbml_version: int,
    strict: bool,
    annotations: Path | None,
    *,
    prepare: bool,
) -> tuple[
    tuple[ConstructionDiagnostic, ...],
    Literal["rust", "libsbml"],
    tuple[str, ...],
    RustDocument | None,
]:
    """Construct and serialize one model, keeping diagnostics local to this write."""
    # Creating the document and annotating it from a
    # file both write annotation resources, and one call writes one document,
    # so both report into one collector, see `collect_resource_losses`. The
    # attributes the document has no place for and the content its fbc
    # version cannot carry are collected the same way, see
    # `collect_attribute_losses` and `collect_content_losses`
    with (
        collect_construction_diagnostics(strict=strict) as construction,
        annotator.collect_resource_losses(),
        collect_attribute_losses(),
        collect_content_losses(),
        collect_authoring_hints(),
    ):
        definition = Document(model=m, sbml_level=sbml_level, sbml_version=sbml_version)

        def check_construction() -> None:
            if strict and any(d.severity != "info" for d in construction.diagnostics):
                raise ConstructionError(construction.diagnostics)

        external = (
            annotator.ModelAnnotator.read_annotations(annotations)
            if annotations is not None
            else None
        )
        written = False
        prepared = None
        first_fallback = 0
        if session := current_session():
            first_fallback = len(session.fallbacks)
            from sbmlutils._native.strict import supports_strict
            from sbmlutils._native.writer import try_write

            if strict and not supports_strict(definition):
                session.fallback("write: strict construction requires libSBML")
            else:
                written, prepared = try_write(
                    session,
                    definition,
                    filepath,
                    prepare=prepare,
                    before_write=check_construction if strict else None,
                    external=external,
                )

        if not written:
            doc = definition.create_sbml()
            del definition
            # Annotate the in-memory document before writing and validating it.
            if external is not None:
                doc = annotator.annotate_sbml_doc(doc, external)

            check_construction()
            write_sbml(doc=doc, filepath=filepath)
            # Release the native tree before validation reads the file into a new one.
            del doc

    reasons = tuple(session.fallbacks[first_fallback:]) if session else ()
    return construction.diagnostics, "rust" if written else "libsbml", reasons, prepared


def create_model(
    model: Model | Iterable[Model],
    filepath: Path,
    sbml_level: int = SBML_LEVEL,
    sbml_version: int = SBML_VERSION,
    validate: bool = True,
    validation_options: ValidationOptions | None = None,
    show_sbml: bool = False,
    annotations: Path | None = None,
    create_antimony: bool = False,
    create_markdown: bool = False,
    raise_on_error: bool = False,
    strict: bool = False,
    strict_preservation: bool = False,
    *,
    create_report: bool = False,
    atomic: bool = False,
    reference_validation: bool | None = None,
) -> FactoryResult:
    """Create SBML model from models.

    For multiple definitions, `Model.merge_definitions` combines their elements
    in memory before writing a single SBML document.

    Additional model annotations can be provided via a file.

    Optional Antimony, Markdown and HTML outputs use the final SBML file.
    Their paths are available on the returned `FactoryResult`.

    :param model: Model or iterable of Model instances which are merged in single model
    :param filepath: Path to write the SBML model to
    :param sbml_level: set SBML level for model generation
    :param sbml_version: set SBML version for model generation
    :param validate: boolean flag to validate the SBML file
    :param validation_options: options for model validation
    :param show_sbml: print the created SBML with syntax highlighting on the console of the package, see `sbmlutils.console`
    :param annotations: Path to annotations file
    :param create_antimony: write the antimony serialization to `*.ant`
    :param create_markdown: export the ODE system to `*.md` with sbmlsim-core
    :param create_report: write a standalone SBML4Humans report to `*.html`
    :param raise_on_error: validate the final file and raise if it has errors,
        even when `validate=False`. By default the file remains available for diagnosis.
    :param atomic: stage and validate the SBML before replacing the destination.
        Implies `raise_on_error=True`. Optional exports run after replacement.
    :param reference_validation: set True to require libSBML. Otherwise the
        selected options apply equally to regular, raising and atomic writes.

    :param strict: reject reported construction losses and undeclared assignment
        targets before writing; independent of final SBML validation

    :param strict_preservation: reject known parser losses before writing

    :return: FactoryResult

    :raises ValueError: if `model` is neither a `Model` nor an iterable of them,
        or `raise_on_error=True` and validation fails (`SBMLValidationError`,
        whose `result` contains the findings)
    :raises PreservationError: if strict preservation rejects known parser losses
        before output is constructed or written
    :raises ConstructionError: if `strict=True` and construction reports losses
        or undeclared assignment targets; no output is written by this call
    :raises OSError: if the SBML could not be written to `filepath`, see
        `write_sbml`. The parent directory is created if it does not exist.
        Validation raises with `raise_on_error=True` or `atomic=True`. Otherwise the final
        validation result is returned in `FactoryResult.validation`, or `None`
        when validation was skipped.
    """
    filepath = Path(filepath)
    for enabled, suffix in (
        (create_antimony, ".ant"),
        (create_markdown, ".md"),
        (create_report, ".html"),
    ):
        if enabled:
            check_output_path(filepath, filepath.with_suffix(suffix))
    raise_on_error = raise_on_error or atomic
    if validation_options is None:
        validation_options = ValidationOptions()
    if reference_validation:
        validation_options = validation_options.for_final_output()
    start = time.perf_counter()

    # merge models (a Model is iterable itself, so it is checked first)
    m: Model
    if isinstance(model, Model):
        m = model
    elif isinstance(model, Iterable):
        m = Model.merge_definitions(model)
    else:
        raise ValueError(f"Unsupported `model` type: {type(model)}")

    if strict_preservation and m.preservation_diagnostics:
        raise PreservationError(m.preservation_diagnostics)

    validation: ValidationResult | None = None
    with ExitStack() as cleanup:
        target = filepath
        if atomic:
            filepath.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(
                dir=filepath.parent, suffix=filepath.suffix, delete=False
            ) as tmp:
                target = Path(tmp.name)
            cleanup.callback(target.unlink, missing_ok=True)
        output = target
        if atomic and filepath.suffix == ".zip":
            # The ZIP member name comes from the filename. Move the archive
            # beside its destination before resolving relative comp sources.
            directory = cleanup.enter_context(TemporaryDirectory(dir=filepath.parent))
            output = Path(directory) / filepath.name
        check_output = validate or raise_on_error or bool(reference_validation)
        diagnostics, writer_backend, writer_fallbacks, prepared = _write_model(
            m,
            output,
            sbml_level,
            sbml_version,
            strict,
            annotations,
            prepare=check_output and validation_options._rust_enabled(),
        )
        if output != target:
            output.replace(target)
        if check_output:
            from sbmlutils.io.sbml import _validate_sbml, validate_sbml

            if prepared is not None:
                validation = _validate_sbml(
                    target,
                    validation_options,
                    str(filepath.resolve()),
                    prepared=prepared,
                )
                del prepared
            elif atomic:
                validation = validate_sbml(
                    target, validation_options, title=str(filepath.resolve())
                )
            else:
                validation = validate_sbml(
                    target, validation_options=validation_options
                )
            if raise_on_error and not validation.is_valid():
                action = "prepared for" if atomic else "written to"
                raise SBMLValidationError(
                    validation,
                    f"SBML {action} '{filepath}' failed validation with "
                    f"{validation.error_count} error(s).",
                )
        if atomic:
            if filepath.is_file():
                target.chmod(filepath.stat().st_mode & 0o777)
            target.replace(filepath)

    console.print(
        Text.assemble(
            ("SBML", "bold"),
            " written to ",
            path_text(filepath),
            (f"  model '{m.sid}', {time.perf_counter() - start:.2f} s", "dim"),
        )
    )

    # Convert the final file, including any annotations.
    antimony_path: Path | None = None
    if create_antimony:
        antimony_path = filepath.with_suffix(".ant")
        antimony_path.write_text(sbml_to_antimony(filepath), encoding="utf-8")
        console.print(
            Text.assemble(
                ("Antimony", "bold"), " written to ", path_text(antimony_path)
            )
        )

    markdown_path = (
        exports.export_ode(filepath, filepath.with_suffix(".md"))
        if create_markdown
        else None
    )
    report_path = exports.create_report(filepath) if create_report else None

    # print created sbml
    if show_sbml:
        console.print(Syntax(read_text(filepath), "xml", word_wrap=True))

    logger.debug("Model '%s' created in %.2f s", m.sid, time.perf_counter() - start)

    return FactoryResult(
        sbml_path=filepath,
        model=m,
        antimony_path=antimony_path,
        markdown_path=markdown_path,
        report_path=report_path,
        validation=validation,
        diagnostics=diagnostics,
        writer_backend=writer_backend,
        writer_fallbacks=writer_fallbacks,
        preservation_diagnostics=m.preservation_diagnostics,
    )
