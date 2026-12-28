"""The elements of the comp package.

External model definitions, submodels, the replacements and deletions
which reference their content, ports and model flattening.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Mapping
from enum import StrEnum
from pathlib import Path
from typing import Any, ClassVar

from rich.text import Text

from sbmlutils._libsbml import libsbml
from sbmlutils.console import console, path_text
from sbmlutils.factory._core import (
    PORT_SUFFIX,
    KeyValuePair,
    OptionalAnnotationsType,
    Sbase,
    _check_attribute,
    _comp_plugin,
    _sid_ref,
)
from sbmlutils.factory.units import UnitDefinition, _check_unit_type
from sbmlutils.io import read_sbml, write_sbml
from sbmlutils.metadata import SBO
from sbmlutils.notes import Notes
from sbmlutils.validation import (
    SBMLValidationError,
    ValidationOptions,
    _comp_prefix_snapshot,
    check,
    log_sbml_error,
    log_sbml_errors_for_doc,
    validate_doc,
)

logger = logging.getLogger(__name__)


class ExternalModelDefinition(Sbase):
    """ExternalModelDefinition.

    `comp:modelRef` is **optional**: a definition without one refers to the
    main model of its source document, which is what
    `resources/models/sbml-test-suite-3.4.0/semantic/01168` does, and such a
    document validates. The empty string `sbmlutils.parser` hands over for a
    definition which states none is therefore not written rather than
    reported.
    """

    _hint_sbo_term: ClassVar[bool] = False

    def __init__(
        self,
        sid: str,
        source: str,
        modelRef: str | Sbase,
        md5: str | None = None,
        name: str | None = None,
        sboTerm: str | None = None,
        metaId: str | None = None,
        annotations: OptionalAnnotationsType = None,
        notes: str | Notes | None = None,
        keyValuePairs: list[KeyValuePair] | None = None,
    ):
        """Create an ExternalModelDefinition."""
        super().__init__(
            sid=sid,
            name=name,
            sboTerm=sboTerm,
            metaId=metaId,
            annotations=annotations,
            notes=notes,
            keyValuePairs=keyValuePairs,
        )
        self.source = source
        self.modelRef = _sid_ref(modelRef)
        self.md5 = md5

    def create_sbml(self, model: libsbml.Model) -> libsbml.ExternalModelDefinition:
        """Create ExternalModelDefinition."""
        doc = model.getSBMLDocument()
        cdoc = doc.getPlugin("comp")
        extdef = cdoc.createExternalModelDefinition()
        self._set_fields(extdef, model)
        return extdef

    def _set_fields(
        self, sbase: libsbml.ExternalModelDefinition, model: libsbml.Model
    ) -> None:
        """Set fields on ExternalModelDefinition."""
        super()._set_fields(sbase, model)
        if self.modelRef:
            _check_attribute(
                sbase.setModelRef(self.modelRef), sbase, "modelRef", self.modelRef, self
            )
        # the source and the md5 are plain strings, which libsbml accepts in
        # every form
        sbase.setSource(self.source)
        if self.md5 is not None:
            sbase.setMd5(self.md5)


class Submodel(Sbase):
    """Submodel."""

    _hint_sbo_term: ClassVar[bool] = False

    def __init__(
        self,
        sid: str,
        modelRef: str | Sbase | None = None,
        timeConversionFactor: str | Sbase | None = None,
        extentConversionFactor: str | Sbase | None = None,
        name: str | None = None,
        sboTerm: str | None = None,
        metaId: str | None = None,
        annotations: OptionalAnnotationsType = None,
        notes: str | Notes | None = None,
        keyValuePairs: list[KeyValuePair] | None = None,
    ):
        """Create a Submodel."""
        super().__init__(
            sid=sid,
            name=name,
            sboTerm=sboTerm,
            metaId=metaId,
            annotations=annotations,
            notes=notes,
            keyValuePairs=keyValuePairs,
        )
        self.modelRef = _sid_ref(modelRef)
        self.timeConversionFactor = _sid_ref(timeConversionFactor)
        self.extentConversionFactor = _sid_ref(extentConversionFactor)

    def create_sbml(self, model: libsbml.Model) -> libsbml.Submodel:
        """Create SBML Submodel."""
        cmodel = model.getPlugin("comp")
        submodel = cmodel.createSubmodel()
        self._set_fields(submodel, model)

        if self.modelRef is None:
            # comp:modelRef is a required attribute; libsbml raises a
            # SWIG TypeError for `setModelRef(None)` rather than reporting
            # an invalid value, so the guard has to sit in front of the
            # call. The document is written anyway (`create_model` reports,
            # it never blocks) and is caught by validation instead, which
            # reports id 1020607 ("Allowed <submodel> attributes") naming
            # 'comp:modelRef' as a missing required attribute, once for
            # every consistency check `ValidationOptions` runs.
            logger.error(
                "Submodel '%s' has no modelRef, which is a required "
                "attribute; the written document will not validate.",
                self.sid,
            )
        else:
            _check_attribute(
                submodel.setModelRef(self.modelRef),
                submodel,
                "modelRef",
                self.modelRef,
                self,
            )
        if self.timeConversionFactor:
            _check_attribute(
                submodel.setTimeConversionFactor(self.timeConversionFactor),
                submodel,
                "timeConversionFactor",
                self.timeConversionFactor,
                self,
            )
        if self.extentConversionFactor:
            _check_attribute(
                submodel.setExtentConversionFactor(self.extentConversionFactor),
                submodel,
                "extentConversionFactor",
                self.extentConversionFactor,
                self,
            )

        return submodel


class SbaseRef(Sbase):
    """SBaseRef.

    The base of `Port`, `ReplacedElement`, `ReplacedBy` and `Deletion`: each
    references an element by one of `portRef`, `idRef`, `unitRef`,
    `metaIdRef`. The SBML spec allows a `<comp:sBaseRef>` to hold a nested
    `<comp:sBaseRef>` child of its own, which continues the reference into a
    submodel of the referenced submodel, to arbitrary depth; `sBaseRef`
    holds that nested reference, an `SbaseRef` in its own right so the chain
    can continue.

    **A `ReplacedElement`, a `ReplacedBy` and a nested `<comp:sBaseRef>` carry
    an `sid` and a `name` in an SBML L3V2 document only**, which is why both
    are optional on them. The two are the generic `id` and `name` SBML core
    gave every `SBase` in L3V2: below L3V2 libsbml answers both setters with
    `LIBSBML_UNEXPECTED_ATTRIBUTE` and the loss is reported with the other
    attributes the document has no place for, see `collect_attribute_losses`.
    libsbml before 5.22.0 wrote neither attribute at any level
    (sbmlteam/libsbml#494). `metaId`, `sboTerm`, notes and annotations
    predate L3V2 and are written at every level, and so are the `sid` and
    `name` of a `Port` and of a `Deletion`, since comp gives both elements an
    `id` and a `name` of their own, written as the package attributes
    `comp:id` and `comp:name`.

    A `Port`, a `ReplacedElement` or a `ReplacedBy` is a convenient, already
    available `SbaseRef` which a caller may reuse for a nested level, and
    whichever class builds it, a nested level is written as a plain
    `<comp:sBaseRef>`, see `_set_fields`. So a `Port` reused as one drops its
    `portType`, its `sid` and its `name`, and a `ReplacedElement` or a
    `ReplacedBy` reused as one drops its `submodelRef`, and a
    `ReplacedElement` also its `deletion` and its `conversionFactor`: none of
    those attributes exists on a `<comp:sBaseRef>`. `sbmlutils.parser` builds
    every nested level as a plain `SbaseRef`.
    """

    _hint_name: ClassVar[bool] = False
    _hint_sbo_term: ClassVar[bool] = False

    def __init__(
        self,
        sid: str | None = None,
        portRef: str | Port | None = None,
        idRef: str | Sbase | None = None,
        unitRef: str | None = None,
        metaIdRef: str | None = None,
        name: str | None = None,
        sboTerm: str | None = None,
        metaId: str | None = None,
        annotations: OptionalAnnotationsType = None,
        notes: str | Notes | None = None,
        keyValuePairs: list[KeyValuePair] | None = None,
        sBaseRef: SbaseRef | None = None,
    ):
        """Create an SBaseRef."""
        super().__init__(
            sid=sid,
            name=name,
            sboTerm=sboTerm,
            metaId=metaId,
            annotations=annotations,
            notes=notes,
            keyValuePairs=keyValuePairs,
        )
        self.portRef = _sid_ref(portRef)
        self.idRef = _sid_ref(idRef)
        self.unitRef = unitRef
        _check_unit_type(self.unitRef, "unitRef", self)
        self.metaIdRef = metaIdRef
        self.sBaseRef = sBaseRef

    def _set_fields(self, sbase: Any, model: Any) -> None:
        """Set the fields of the created libsbml `SBaseRef` (or subclass).

        Args:
            sbase: the libsbml object created by `create_sbml`, one of
                `libsbml.Port`, `libsbml.ReplacedElement`,
                `libsbml.ReplacedBy`, `libsbml.Deletion` or, for a nested
                reference, `libsbml.SBaseRef` itself
            model: the `libsbml.Model` the object belongs to; `None` for a
                nested reference, which is written without a model, the
                meaning `None` has for a `KeyValuePair` and for the children
                of an uncertainty, see `Model._fill_sbml`
        """
        super()._set_fields(sbase, model)

        # exactly one of the four references is written. `<comp:port>` is the
        # one of them which cannot carry a `comp:portRef`: libsbml answers
        # `Port.setPortRef` with `LIBSBML_OPERATION_FAILED` whatever the
        # value, since comp does not let a port reference another port
        if self.portRef is not None:
            _check_attribute(
                sbase.setPortRef(self.portRef), sbase, "portRef", self.portRef, self
            )
        if self.idRef is not None:
            _check_attribute(
                sbase.setIdRef(self.idRef), sbase, "idRef", self.idRef, self
            )
        if self.unitRef is not None:
            unit_str = UnitDefinition.get_uid_for_unit(unit=self.unitRef)
            _check_attribute(
                sbase.setUnitRef(unit_str), sbase, "unitRef", unit_str, self
            )
        if self.metaIdRef is not None:
            _check_attribute(
                sbase.setMetaIdRef(self.metaIdRef),
                sbase,
                "metaIdRef",
                self.metaIdRef,
                self,
            )
        if self.sBaseRef is not None:
            nested: libsbml.SBaseRef = sbase.createSBaseRef()
            # written through the base class explicitly rather than through
            # `self.sBaseRef._set_fields`: a nested reference is always a
            # plain `<comp:sBaseRef>` in the SBML written, never a
            # `<comp:port>`, `<comp:replacedElement>` or
            # `<comp:replacedBy>`, whatever python class built it (a `Port`
            # is a convenient, already available `SbaseRef` a caller may
            # reuse for a nested level; its `portType` is a construction
            # convenience of `Port.create_sbml`, not a field of
            # `_set_fields`, so it is silently not applied to the nested
            # level, and a `ReplacedElement`/`ReplacedBy` passed here would
            # otherwise raise `AttributeError` on `setSubmodelRef`, which
            # `libsbml.SBaseRef` does not implement). `model` is passed as
            # `None`, which means the nested level is written without a
            # model, see `Model._fill_sbml`: none of the four subclasses
            # exposes `port`, `uncertainties` or `replacedBy` through its
            # constructor, so the only child a nested level carries is a
            # key-value pair, whose own port has nowhere to be created and
            # is reported, see `Sbase._port_loss`.
            SbaseRef._set_fields(self.sBaseRef, nested, None)


class ReplacedElement(SbaseRef):
    """ReplacedElement.

    comp writes a `<comp:replacedElement>` inside the element it replaces,
    and `Model.replaced_elements` holds it next to that element instead, with
    `elementRef` naming it. `elementRef` is therefore a pointer inside
    sbmlutils, it is not written into the document: `create_sbml` resolves it
    against the model the replacement is written in, as the id of an element,
    of a unit definition, which lives in a namespace of its own and which
    `getElementBySId` does not answer with, or, for an element which has no
    id at all, as its metaid. An SBML rule, an initial assignment, an event
    assignment and a kinetic law have an id only from SBML L3V2 on, and the
    SBML test suite replaces a rate rule which carries a metaid and no id.

    Set `unit_owner=True` to name a unit definition even when another
    element has the same ID. The parser sets this flag for replacements on
    unit definitions. Otherwise the resolution order is element ID, unit
    definition ID, then metaid. A caller which names an element by its metaid
    is responsible for that metaid being the id of nothing else in the same
    model; `sbmlutils.parser` uses a metaid only for an element which has no
    id and reports the replacement as a loss instead of writing it when the
    metaid is the id of an element or of a unit definition of the same model,
    see `_replaced_element_ref`.
    """

    def __init__(
        self,
        sid: str | None = None,
        elementRef: str | Sbase = "",
        submodelRef: str | Submodel = "",
        deletion: str | Deletion | None = None,
        conversionFactor: str | Sbase | None = None,
        portRef: str | Port | None = None,
        idRef: str | Sbase | None = None,
        unitRef: str | None = None,
        metaIdRef: str | None = None,
        name: str | None = None,
        sboTerm: str | None = None,
        metaId: str | None = None,
        annotations: OptionalAnnotationsType = None,
        notes: str | Notes | None = None,
        keyValuePairs: list[KeyValuePair] | None = None,
        sBaseRef: SbaseRef | None = None,
        *,
        unit_owner: bool = False,
    ):
        """Create a ReplacedElement.

        Args:
            sid: the id of the replacement, which libsbml writes into no
                document, see the class docstring of `SbaseRef`
            unit_owner: resolve `elementRef` only in the unit namespace
            elementRef: the element of this model which is replaced, see the
                class docstring. comp requires it, and it carries an empty
                default only because the optional `sid` keeps its position in
                front of it; a replacement whose `elementRef` names no element
                of the model is refused when it is written
            submodelRef: the id of the submodel the replacing element lives
                in, `comp:submodelRef`. comp requires it, and it carries an
                empty default for the same reason; the empty string is what
                the parser hands over for a document which states none, and
                libsbml leaves the attribute unset for it
            deletion: the id of the deletion of the submodel this replacement
                refers to
            conversionFactor: the id of the parameter the values of the
                replaced element are converted with
            portRef: the port of the submodel which names the replacing element
            idRef: the id of the replacing element in the submodel
            unitRef: the id of the replacing unit definition in the submodel
            metaIdRef: the metaid of the replacing element in the submodel
            name: the name of the replacement, which libsbml writes into no
                document either
            sboTerm: the SBO term of the replacement
            metaId: the meta id of the replacement
            annotations: the annotations of the replacement
            notes: the notes of the replacement
            keyValuePairs: the fbc key value pairs of the replacement
            sBaseRef: the nested `<comp:sBaseRef>` which continues the
                reference into a submodel of the submodel
        """
        super().__init__(
            sid=sid,
            portRef=portRef,
            idRef=idRef,
            unitRef=unitRef,
            metaIdRef=metaIdRef,
            name=name,
            sboTerm=sboTerm,
            metaId=metaId,
            annotations=annotations,
            notes=notes,
            keyValuePairs=keyValuePairs,
            sBaseRef=sBaseRef,
        )
        self.elementRef = _sid_ref(elementRef)
        self.unit_owner = unit_owner
        self.submodelRef = _sid_ref(submodelRef)
        self.deletion = _sid_ref(deletion)
        self.conversionFactor = _sid_ref(conversionFactor)

    def create_sbml(self, model: libsbml.Model) -> libsbml.ReplacedElement:
        """Create the libsbml.ReplacedElement inside the element it replaces.

        Args:
            model: the libsbml.Model, or libsbml.ModelDefinition, the
                replacement is written in, which `elementRef` is resolved
                against

        Returns:
            the created libsbml.ReplacedElement

        Raises:
            ValueError: if `elementRef` names no element of the model
        """
        # resolve the element the replacement is written into, see the class
        # docstring on the three things `elementRef` can name
        if self.unit_owner:
            e = model.getUnitDefinition(self.elementRef)
        else:
            e = (
                model.getElementBySId(self.elementRef)
                or model.getUnitDefinition(self.elementRef)
                or model.getElementByMetaId(self.elementRef)
            )
        if not e:
            raise ValueError(
                f"No SBML element, UnitDefinition or metaid found for "
                f"elementRef: '{self.elementRef}' in '{self}'"
            )

        eplugin = e.getPlugin("comp")
        obj = eplugin.createReplacedElement()
        self._set_fields(obj, model)

        return obj

    def _set_fields(self, sbase: libsbml.ReplacedElement, model: libsbml.Model) -> None:
        super()._set_fields(sbase, model)
        _check_attribute(
            sbase.setSubmodelRef(self.submodelRef),
            sbase,
            "submodelRef",
            self.submodelRef,
            self,
        )
        if self.deletion:
            _check_attribute(
                sbase.setDeletion(self.deletion), sbase, "deletion", self.deletion, self
            )
        if self.conversionFactor:
            _check_attribute(
                sbase.setConversionFactor(self.conversionFactor),
                sbase,
                "conversionFactor",
                self.conversionFactor,
                self,
            )


class ReplacedBy(SbaseRef):
    """ReplacedBy: an element of this model is replaced by one of a submodel."""

    def __init__(
        self,
        sid: str | None = None,
        elementRef: str | Sbase = "",
        submodelRef: str | Submodel = "",
        portRef: str | Port | None = None,
        idRef: str | Sbase | None = None,
        unitRef: str | None = None,
        metaIdRef: str | None = None,
        name: str | None = None,
        sboTerm: str | None = None,
        metaId: str | None = None,
        annotations: OptionalAnnotationsType = None,
        notes: str | Notes | None = None,
        keyValuePairs: list[KeyValuePair] | None = None,
        sBaseRef: SbaseRef | None = None,
    ):
        """Create a ReplacedBy.

        Args:
            sid: the id of the replacement, which libsbml writes into no
                document, see the class docstring of `SbaseRef`
            elementRef: the element of this model which is replaced. A
                `<comp:replacedBy>` is written inside that element, which
                `create_sbml` is handed, so this is a pointer inside sbmlutils
                and is not written; it carries an empty default only because
                the optional `sid` keeps its position in front of it
            submodelRef: the id of the submodel the replacing element lives
                in, `comp:submodelRef`. comp requires it, and it carries an
                empty default for the same reason; the empty string is what
                the parser hands over for a document which states none, and
                libsbml leaves the attribute unset for it
            portRef: the port of the submodel which names the replacing element
            idRef: the id of the replacing element in the submodel
            unitRef: the id of the replacing unit definition in the submodel
            metaIdRef: the metaid of the replacing element in the submodel
            name: the name of the replacement, which libsbml writes into no
                document either
            sboTerm: the SBO term of the replacement
            metaId: the meta id of the replacement
            annotations: the annotations of the replacement
            notes: the notes of the replacement
            keyValuePairs: the fbc key value pairs of the replacement
            sBaseRef: the nested `<comp:sBaseRef>` which continues the
                reference into a submodel of the submodel
        """
        super().__init__(
            sid=sid,
            portRef=portRef,
            idRef=idRef,
            unitRef=unitRef,
            metaIdRef=metaIdRef,
            name=name,
            sboTerm=sboTerm,
            metaId=metaId,
            annotations=annotations,
            notes=notes,
            keyValuePairs=keyValuePairs,
            sBaseRef=sBaseRef,
        )
        self.elementRef = _sid_ref(elementRef)
        self.submodelRef = _sid_ref(submodelRef)

    def create_sbml(
        self, sbase: libsbml.SBase, model: libsbml.Model
    ) -> libsbml.ReplacedBy:
        """Create SBML ReplacedBy."""
        sbase_comp: libsbml.CompSBasePlugin = _comp_plugin(
            sbase, f"The replacedBy of {sbase.getElementName()} '{sbase.getId()}'"
        )
        rby: libsbml.ReplacedBy = sbase_comp.createReplacedBy()
        self._set_fields(rby, model)

        return rby

    def _set_fields(self, sbase: libsbml.ReplacedBy, model: libsbml.Model) -> None:
        """Set fields in ReplacedBy."""
        super()._set_fields(sbase, model)
        _check_attribute(
            sbase.setSubmodelRef(self.submodelRef),
            sbase,
            "submodelRef",
            self.submodelRef,
            self,
        )


class Deletion(SbaseRef):
    """Deletion.

    A deletion is identified by the element of the submodel it references,
    like a replaced element, so it is not hinted to carry a name or an sboTerm.
    """

    def __init__(
        self,
        sid: str,
        submodelRef: str | Submodel,
        portRef: str | Port | None = None,
        idRef: str | Sbase | None = None,
        unitRef: str | None = None,
        metaIdRef: str | None = None,
        name: str | None = None,
        sboTerm: str | None = None,
        metaId: str | None = None,
        annotations: OptionalAnnotationsType = None,
        notes: str | Notes | None = None,
        keyValuePairs: list[KeyValuePair] | None = None,
        sBaseRef: SbaseRef | None = None,
    ):
        """Initialize Deletion."""
        super().__init__(
            sid=sid,
            portRef=portRef,
            idRef=idRef,
            unitRef=unitRef,
            metaIdRef=metaIdRef,
            name=name,
            sboTerm=sboTerm,
            metaId=metaId,
            annotations=annotations,
            notes=notes,
            keyValuePairs=keyValuePairs,
            sBaseRef=sBaseRef,
        )
        self.submodelRef = _sid_ref(submodelRef)

    def create_sbml(self, model: libsbml.Model) -> libsbml.Deletion:
        """Create the libsbml.Deletion inside the submodel it deletes from.

        Args:
            model: the libsbml.Model, or libsbml.ModelDefinition, the
                submodel of the deletion lives in

        Returns:
            the created libsbml.Deletion

        Raises:
            ValueError: if the document does not declare the comp package, or
                if `submodelRef` names no submodel of the model
        """
        cmodel: libsbml.CompModelPlugin = _comp_plugin(model, f"The deletion '{self}'")
        submodel: libsbml.Submodel | None = cmodel.getSubmodel(self.submodelRef)
        if submodel is None:
            # a `<comp:deletion>` is written inside the submodel it names, so
            # a name which is no submodel of this model has nowhere to go;
            # named the way `ReplacedElement` names an `elementRef` it cannot
            # resolve
            raise ValueError(
                f"No submodel found for submodelRef: '{self.submodelRef}' in '{self}'"
            )
        deletion: libsbml.Deletion = submodel.createDeletion()
        self._set_fields(deletion, model)

        return deletion


class PortType(StrEnum):
    """Supported port types."""

    PORT = "port"
    INPUT_PORT = "input port"
    OUTPUT_PORT = "output port"


class Port(SbaseRef):
    """Port.

    Ports are stored in an optional child ListOfPorts object, which, if
    present, must contain one or more Port objects.  All of the Ports
    present in the ListOfPorts collectively define the 'port interface' of
    the Model.

    `portType` is an authoring convenience: a port which states no `sboTerm`
    is given the SBO term of its port type, `SBO:0000599` for the plain
    `PortType.PORT` of the default. `portType=None` asks for neither, which is
    what a port read from a document states: SBML has no port type, the
    document either carries an sboTerm or it does not, and inventing one would
    make a round trip of a port without an sboTerm write one.
    """

    #: the SBO term which stands for each port type
    _SBO_FOR_PORT_TYPE: ClassVar[dict[PortType, SBO]] = {
        PortType.PORT: SBO.PORT,
        PortType.INPUT_PORT: SBO.INPUT_PORT,
        PortType.OUTPUT_PORT: SBO.OUTPUT_PORT,
    }

    def __init__(
        self,
        sid: str,
        portRef: str | Port | None = None,
        idRef: str | Sbase | None = None,
        unitRef: str | None = None,
        metaIdRef: str | None = None,
        portType: PortType | None = PortType.PORT,
        name: str | None = None,
        sboTerm: str | None = None,
        metaId: str | None = None,
        annotations: OptionalAnnotationsType = None,
        notes: str | Notes | None = None,
        keyValuePairs: list[KeyValuePair] | None = None,
        sBaseRef: SbaseRef | None = None,
    ):
        """Create a Port."""
        super().__init__(
            sid=sid,
            portRef=portRef,
            idRef=idRef,
            unitRef=unitRef,
            metaIdRef=metaIdRef,
            name=name,
            sboTerm=sboTerm,
            metaId=metaId,
            annotations=annotations,
            notes=notes,
            keyValuePairs=keyValuePairs,
            sBaseRef=sBaseRef,
        )
        self.portType = portType

    def create_sbml(self, model: libsbml.Model) -> libsbml.Port:
        """Create the libsbml.Port in the given model.

        Args:
            model: the libsbml.Model, or libsbml.ModelDefinition, the port is
                created in

        Returns:
            the created libsbml.Port

        Raises:
            ValueError: if the document does not declare the comp package
        """
        cmodel: libsbml.CompModelPlugin = _comp_plugin(model, f"Port '{self.sid}'")
        p = cmodel.createPort()
        self._set_fields(p, model)

        if self.sboTerm is None and self.portType is not None:
            sbo: SBO = Port._SBO_FOR_PORT_TYPE[self.portType]
            p.setSBOTerm(sbo.value.replace("_", ":"))

        return p


type _PortRefs = Mapping[str, str] | list[str] | tuple[str, ...]


def create_external_model_definition(
    doc_comp: libsbml.CompSBMLDocumentPlugin,
    emd_id: str,
    source: str,
    model_ref: str | None = None,
) -> libsbml.ExternalModelDefinition:
    """Create comp ExternalModelDefinition.

    :param doc_comp: SBMLDocument comp plugin
    :param emd_id: id of external model definition
    :param source: source, resolved relative to the location of the document
    :param model_ref: id of the model in the external document; without it the
        definition is the main model of the external document
    :return: the created external model definition
    """
    extdef: libsbml.ExternalModelDefinition = doc_comp.createExternalModelDefinition()
    extdef.setId(emd_id)
    extdef.setName(emd_id)
    if model_ref is not None:
        extdef.setModelRef(model_ref)
    extdef.setSource(source)
    return extdef


def add_submodel_from_emd(
    model_comp: libsbml.CompModelPlugin,
    submodel_id: str,
    emd: libsbml.ExternalModelDefinition,
) -> libsbml.Submodel:
    """Add submodel to the model from given ExternalModelDefinition.

    The `comp:modelRef` of a submodel is the id of the external model
    definition in the same document, not the `comp:modelRef` of the definition,
    which is the id of the model in the external document.

    :param model_comp: Model comp plugin
    :param submodel_id: id of the submodel
    :param emd: external model definition the submodel instantiates
    :return: the created submodel
    """
    submodel: libsbml.Submodel = model_comp.createSubmodel()
    submodel.setId(submodel_id)
    submodel.setModelRef(emd.getId())

    referenced_model: libsbml.Model | None = emd.getReferencedModel()
    if referenced_model and referenced_model.isSetSBOTerm():
        submodel.setSBOTerm(referenced_model.getSBOTerm())
    return submodel


def create_ports(
    model: libsbml.Model,
    portRefs: _PortRefs | None = None,
    idRefs: _PortRefs | None = None,
    unitRefs: _PortRefs | None = None,
    metaIdRefs: _PortRefs | None = None,
    portType: PortType = PortType.PORT,
    suffix: str = PORT_SUFFIX,
) -> list[libsbml.Port]:
    """Create ports using the factory rules for references and SBO terms.

    Supply a mapping from port IDs to references, or a list or tuple of
    references to generate port IDs by appending `suffix`. Supply exactly one
    group. SBML comp does not allow a port to reference another port.
    """
    if portRefs is not None:
        raise ValueError("A port cannot reference another port via portRefs.")
    groups = [
        (attribute, refs)
        for attribute, refs in (
            ("idRef", idRefs),
            ("unitRef", unitRefs),
            ("metaIdRef", metaIdRefs),
        )
        if refs is not None
    ]
    if len(groups) != 1:
        raise ValueError("Supply exactly one of idRefs, unitRefs or metaIdRefs.")
    attribute, refs = groups[0]
    pairs = (
        refs.items()
        if isinstance(refs, Mapping)
        else ((ref + suffix, ref) for ref in refs)
    )
    ports = []
    for sid, ref in pairs:
        reference: dict[str, Any] = {attribute: ref}
        port = Port(sid=sid, name=f"port {ref}", portType=portType, **reference)
        ports.append(port.create_sbml(model))
    return ports


def flatten_sbml(
    sbml_path: Path | str,
    sbml_flat_path: Path | str,
    leave_ports: bool = True,
    validate: bool = False,
    *,
    validation_options: ValidationOptions | None = None,
) -> libsbml.SBMLDocument:
    """Flatten given SBML file.

    For in-memory conversion to Core XML with explicitly supplied external
    documents and no retained ports, see `sbmlutils.native.flatten_document`.

    A relative path is relative to the working directory, which is never
    changed. libsbml resolves the `comp:source` of an external model definition
    against the location of the document which names it, i.e. relative to the
    directory of `sbml_path`, and of the external files in turn.

    libsbml opens the file of an external model definition itself, and on
    Windows it does so with the narrow (ANSI) file API, which cannot open a
    path with a non-ASCII character: a model with external model definitions
    in such a directory cannot be flattened on Windows. `sbml_path` and
    `sbml_flat_path` themselves may be any path, a path libsbml cannot open
    is read and written by python.

    :param sbml_path: input path to SBML file to flatten (should be a comp model)
    :param sbml_flat_path: output path for flat SBML
    :param leave_ports: boolean flag to leave ports in flattened model.
    :param validate: validate the comp model before flattening it, see
        `flatten_sbml_doc`

    :param validation_options: checks to run when validate is True
    :return: flattened SBMLDocument

    :raises ValueError: if the file cannot be read, has no model, or libsbml
        cannot flatten the document, see `flatten_sbml_doc`
    """
    doc = read_sbml(source=Path(sbml_path))
    return flatten_sbml_doc(
        doc,
        leave_ports=leave_ports,
        sbml_flat_path=Path(sbml_flat_path),
        validate=validate,
        validation_options=validation_options,
    )


def flatten_sbml_doc(
    doc: libsbml.SBMLDocument,
    sbml_flat_path: Path | None = None,
    leave_ports: bool = True,
    validate: bool = False,
    *,
    validation_options: ValidationOptions | None = None,
) -> libsbml.SBMLDocument:
    """Flatten SBMLDocument.

    The document is flattened in place. Pass `validate=True` to check the
    original model with the selected backend before conversion. This is
    optional because `create_model` normally validates the file when it is
    written. Without this check an invalid model can be
    flattened into a wrong flat model which is itself valid, e.g. a replacement
    of a species by a parameter drops the species, a duplicate id in a model
    definition keeps one of the two elements, and a conversion factor with an
    unknown id is dropped.

    A document with errors from reading it is not flattened. A submodel, an
    external model definition or a replaced element which cannot be resolved
    fails the flattening either way; without the validation libsbml finds such
    a reference during the conversion, so the document is then left partly
    flattened.

    The flat model has the attributes of the model of the document only. The
    conversion factor and the units which species and compartments of a
    submodel inherit from their own model are therefore written on these
    elements before the conversion, which does not change what a model means.
    An element with a value of its own keeps it. This includes the models of
    external model definitions, whose files are not changed.

    The flat model keeps the attributes of the model of the document. If an
    element of a submodel has no such value from its own model, it would take
    the attribute of the model of the document. That attribute is then set on
    the elements of the model of the document and removed from the model.
    libSBML alone and tools which flatten with it, such as RoadRunner, let
    the element of the submodel take the attribute instead. `timeUnits` and
    `extentUnits` stay on the model in any case.

    If an output path is provided the file is written to the output path.

    :param doc: SBMLDocument to flatten.
    :param sbml_flat_path: Path to write flattened SBMLDocument to
    :param leave_ports: flag to leave ports
    :param validate: validate the comp model before flattening it, so that an
        invalid model is not flattened and the document is left as it is
    :param validation_options: choose validation checks and backend
    :raises SBMLValidationError: if the selected checks find errors

    :return: SBMLDocument

    :raises ValueError: if the document has no model, e.g. a library of comp
        model definitions, which has nothing to flatten them into
    """
    if doc.getModel() is None:
        raise ValueError(
            "SBML without a model cannot be flattened, a document with only "
            "model definitions has no model to flatten them into."
        )
    # a file which could not be read or opened has no model and is rejected
    # above, so an error here comes from the content of the document; the
    # converter flattens such a document when it does not validate it
    if _num_errors(doc) > 0:
        logger.error("SBML errors in doc, see SBMLDocument error log.")
        log_sbml_errors_for_doc(doc)
        raise ValueError("SBML could not be flattened due to errors.")

    if validate:
        validation = validate_doc(doc, validation_options=validation_options)
        if not validation.is_valid():
            for error in validation.errors:
                log_sbml_error(error)
            raise SBMLValidationError(
                validation, "SBML could not be flattened due to errors."
            )

    # The libSBML converter also assumes the literal prefix "comp". Convert
    # aliased documents on a normalized snapshot, then update the original.
    original = doc
    plugin = doc.getPlugin("comp")
    if plugin is not None and plugin.getPrefix() != "comp":
        doc = _comp_prefix_snapshot(doc, plugin)

    _inline_submodel_defaults(doc)

    # converter options
    props = libsbml.ConversionProperties()
    props.addOption("flatten comp", True)  # Invokes CompFlatteningConverter
    props.addOption("leavePorts", leave_ports)  # Indicates whether to leave ports
    props.addOption("abortIfUnflattenable", "none")
    props.addOption("performValidation", False)

    # flatten
    current = time.perf_counter()
    result = doc.convert(props)
    # the converter reports a replaced element it cannot resolve in the error
    # log and still returns success
    flattened_status = (
        result == libsbml.LIBSBML_OPERATION_SUCCESS and _num_errors(doc) == 0
    )

    seconds = time.perf_counter() - current
    if not flattened_status:
        logger.error("Flattening of %s failed after %.3f s.", doc, seconds)
        log_sbml_errors_for_doc(doc)
        raise ValueError("SBML could not be flattened due to errors.")

    if original is not doc:
        if (retained := doc.getPlugin("comp")) is not None:
            # The original document still declares its own prefix. Put
            # retained ports in that namespace before attaching the model.
            doc = _comp_prefix_snapshot(doc, retained, plugin.getPrefix())
            plugin.getListOfExternalModelDefinitions().clear()
            plugin.getListOfModelDefinitions().clear()
        elif not check(
            original.disablePackage(plugin.getURI(), plugin.getPrefix()),
            "remove the original comp package",
        ):
            raise ValueError("Cannot remove the original comp definitions")
        if not check(original.setModel(doc.getModel()), "install flattened model"):
            raise ValueError("Cannot install the flattened model")
        doc = original

    if sbml_flat_path is not None:
        write_sbml(doc, filepath=sbml_flat_path)
        console.print(
            Text.assemble(
                ("Flat SBML", "bold"),
                " written to ",
                path_text(sbml_flat_path),
                (f"  {seconds:.3f} s", "dim"),
            )
        )
    else:
        console.print(
            Text.assemble(
                ("Flattened", "bold"), " ", str(doc), (f"  {seconds:.3f} s", "dim")
            )
        )

    return doc


def _inline_model_defaults(model: libsbml.Model) -> None:
    """Set the values which species and compartments inherit from their model.

    A species without a conversion factor or substance units and a compartment
    without units use those of the `<model>`. This does not change what the
    model means.

    Args:
        model: SBML Level 3 model, changed in place

    Raises:
        ValueError: if libsbml rejects a value
    """

    def assign(code: int, attribute: str, element: libsbml.SBase) -> None:
        if not check(code, f"set {attribute} on '{element.getId()}'"):
            raise ValueError(
                f"Cannot set the '{attribute}' of the model '{model.getId()}' "
                f"on '{element.getId()}'."
            )

    for species in model.getListOfSpecies():
        if model.isSetConversionFactor() and not species.isSetConversionFactor():
            assign(
                species.setConversionFactor(model.getConversionFactor()),
                "conversionFactor",
                species,
            )
        if model.isSetSubstanceUnits() and not species.isSetSubstanceUnits():
            assign(
                species.setSubstanceUnits(model.getSubstanceUnits()),
                "substanceUnits",
                species,
            )

    default_units = {
        3: model.getVolumeUnits(),
        2: model.getAreaUnits(),
        1: model.getLengthUnits(),
    }
    for compartment in model.getListOfCompartments():
        units = default_units.get(compartment.getSpatialDimensionsAsDouble())
        if units and not compartment.isSetUnits():
            assign(compartment.setUnits(units), "units", compartment)


def _open_elements(model: libsbml.Model, attribute: str) -> bool:
    """Check if an element of the model would take the attribute of its model.

    Args:
        model: SBML Level 3 model whose own inherited values are already set
            on its elements, see `_inline_model_defaults`
        attribute: `conversionFactor`, `substanceUnits`, `volumeUnits`,
            `areaUnits` or `lengthUnits`

    Returns:
        True if a species or compartment has no value of its own for it
    """
    if attribute == "conversionFactor":
        return any(not s.isSetConversionFactor() for s in model.getListOfSpecies())
    if attribute == "substanceUnits":
        return any(not s.isSetSubstanceUnits() for s in model.getListOfSpecies())
    dimensions = {"volumeUnits": 3, "areaUnits": 2, "lengthUnits": 1}[attribute]
    return any(
        c.getSpatialDimensionsAsDouble() == dimensions and not c.isSetUnits()
        for c in model.getListOfCompartments()
    )


def _unset_model_defaults(model: libsbml.Model, attributes: list[str]) -> None:
    """Remove attributes which species and compartments inherit from a model.

    The values are on the elements of the model when this is called, so the
    model means the same without them.

    Args:
        model: SBML Level 3 model, changed in place
        attributes: names out of `conversionFactor`, `substanceUnits`,
            `volumeUnits`, `areaUnits` and `lengthUnits`

    Raises:
        ValueError: if libsbml rejects the change
    """
    unset = {
        "conversionFactor": model.unsetConversionFactor,
        "substanceUnits": model.unsetSubstanceUnits,
        "volumeUnits": model.unsetVolumeUnits,
        "areaUnits": model.unsetAreaUnits,
        "lengthUnits": model.unsetLengthUnits,
    }
    for attribute in attributes:
        if not check(unset[attribute](), f"unset {attribute} on '{model.getId()}'"):
            raise ValueError(
                f"Cannot remove the '{attribute}' of the model '{model.getId()}'."
            )


def _inline_submodel_defaults(doc: libsbml.SBMLDocument) -> None:
    """Set the inherited values in every model which the document instantiates.

    Flattening moves the elements of a submodel into the model of the document
    and drops the attributes of the model they came from. The models are
    reached from the submodels of the model of the document, so a definition
    which is not used is not resolved.

    The flat model keeps the attributes of the model of the document. An
    element of a submodel which has no value from its own model would take
    such an attribute, although it belongs to another model. Only then the
    values of the model of the document are set on its own elements and the
    attribute is removed from it. A document in which every element of the
    submodels has its value keeps all attributes of its model. `timeUnits` and
    `extentUnits` are always kept, no element can carry them.

    libsbml keeps the document of an external model definition it resolved and
    flattens that copy, so a change of its model is part of the flat model
    while the file stays as it is. A reference which cannot be resolved is
    skipped here and reported by the conversion.

    Args:
        doc: comp document, its model definitions are changed in place

    Raises:
        ValueError: if libsbml rejects a value
    """
    top: libsbml.Model = doc.getModel()
    seen: set[tuple[str, str]] = set()
    instantiated: list[libsbml.Model] = []
    pending: list[libsbml.Model] = [top]
    while pending:
        model = pending.pop()
        model_plugin = model.getPlugin("comp")
        owner: libsbml.SBMLDocument | None = model.getSBMLDocument()
        doc_plugin = owner.getPlugin("comp") if owner is not None else None
        if model_plugin is None or owner is None or doc_plugin is None:
            continue
        for submodel in model_plugin.getListOfSubmodels():
            model_ref = submodel.getModelRef()
            referenced: libsbml.Model | None = doc_plugin.getModelDefinition(model_ref)
            if referenced is None:
                external = doc_plugin.getExternalModelDefinition(model_ref)
                if external is not None:
                    referenced = external.getReferencedModel()
            if referenced is None:
                continue
            referenced_doc = referenced.getSBMLDocument()
            key = (
                referenced_doc.getLocationURI() if referenced_doc is not None else "",
                referenced.getId(),
            )
            if key in seen:
                continue
            seen.add(key)
            _inline_model_defaults(referenced)
            instantiated.append(referenced)
            pending.append(referenced)

    is_set = {
        "conversionFactor": top.isSetConversionFactor,
        "substanceUnits": top.isSetSubstanceUnits,
        "volumeUnits": top.isSetVolumeUnits,
        "areaUnits": top.isSetAreaUnits,
        "lengthUnits": top.isSetLengthUnits,
    }
    taken_over = [
        attribute
        for attribute, model_has in is_set.items()
        if model_has() and any(_open_elements(m, attribute) for m in instantiated)
    ]
    if taken_over:
        _inline_model_defaults(top)
        _unset_model_defaults(top, taken_over)


def _num_errors(doc: libsbml.SBMLDocument) -> int:
    """Count the errors and fatal errors in the error log of a document.

    :param doc: SBMLDocument whose error log is counted

    :return: number of entries with the severity error or fatal
    """
    log: libsbml.SBMLErrorLog = doc.getErrorLog()
    return log.getNumFailsWithSeverity(
        libsbml.LIBSBML_SEV_ERROR
    ) + log.getNumFailsWithSeverity(libsbml.LIBSBML_SEV_FATAL)
