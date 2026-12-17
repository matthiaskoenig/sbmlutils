"""Annotation of SBML models.

Handle the XML annotations and notes in SBML.
Annotate models from information in annotation csv files.
Thereby a model can be fully annotated from information
stored in a separate annotation store.

Annotation is performed via searching for ontology terms which describe the model and
model components.
A standard workflow is looking up the components for instance in things like OLS
ontology lookup service.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any

import libsbml
from pymetadata.core.annotation import RDFAnnotation as Annotation
from pymetadata.core.miriam import BQB, BQM
from rich.text import Text

from sbmlutils import utils
from sbmlutils.console import console, path_text
from sbmlutils.io.files import is_file
from sbmlutils.io.sbml import read_sbml, write_sbml

if TYPE_CHECKING:
    import pandas as pd

from ..validation import ScopedLossCollector, check, record_construction_diagnostic

logger = logging.getLogger(__name__)

#: the collection a resource is reported under when pymetadata parses none
#: from it; such a resource has no collection to group it under and is
#: reported under this key rather than dropped from the report
_UNKNOWN_COLLECTION: str = "<no collection>"

#: why the canonical resource of an annotation cannot be written, one
#: constant per kind of loss so that no message is built for a resource
_NO_TERM: str = "pymetadata parses no term from the resource"
_DROPPED_COLLECTION: str = "pymetadata writes the resource without its collection"
_NOT_PARSED_AGAIN: str = "the canonical resource cannot be parsed again"


@dataclass
class _CollectionLoss:
    """The resources of one collection which were written as given.

    Attributes:
        count: how many resources of the collection were written as given
        example: the first of them, named in the report
        reasons: the reasons they were written as given; one collection has
            one reason in practice, a set keeps the report honest if not
    """

    count: int = 0
    example: str = ""
    reasons: set[str] = field(default_factory=set)


def _report_collection_loss(collection: str, loss: _CollectionLoss) -> None:
    """Report the resources of one collection which were written as given.

    Args:
        collection: the collection the resources belong to
        loss: the count, the example and the reasons
    """
    logger.warning(
        "%s annotation resource(s) of the collection '%s' are written as "
        "given, e.g. '%s': %s.",
        loss.count,
        collection,
        loss.example,
        "; ".join(sorted(loss.reasons)),
    )


#: the resources written as given in the document currently being written,
#: keyed by collection, see `ScopedLossCollector`
_resource_losses: ScopedLossCollector[str, _CollectionLoss] = ScopedLossCollector(
    "sbmlutils_resource_losses", _report_collection_loss
)


def collect_resource_losses() -> AbstractContextManager[None]:
    """Report the resources written as given once per collection.

    An annotation resource which pymetadata cannot canonicalize without
    changing what it says is written as given, see `_resource_for_cvterm`.
    A document can hold tens of thousands of resources of one collection, and
    what is malformed in one of them is as a rule malformed in all of them.
    Inside this context each of them is collected and logged as a single
    warning per collection, in the order of the collection ids; the detail of
    every single resource is logged at debug. Outside it, every resource is
    warned about on its own.

    The context is entered by the code which writes a whole document. A
    context inside an active one collects into it and reports nothing of its
    own, so that a document which is created and then annotated from a file
    is still reported once.

    Returns:
        the context manager
    """
    return _resource_losses.scope()


def _record_loss(annotation: Annotation, normalized: str | None, reason: str) -> None:
    """Report that a resource is written as given rather than canonicalized.

    Inside a `collect_resource_losses` context the resource is collected,
    to be reported once for its collection, and the detail is logged at
    debug. Outside one nothing would ever report it, so it is warned about
    on its own.

    Args:
        annotation: the annotation whose resource is written as given
        normalized: the canonical resource which is not written
        reason: why the canonical resource cannot be written
    """
    record_construction_diagnostic(
        "annotation_resource_fallback",
        reason,
        severity="info",
        example=annotation.resource,
    )
    collection: str = annotation.collection or _UNKNOWN_COLLECTION
    loss = _resource_losses.group(
        collection, lambda: _CollectionLoss(example=annotation.resource)
    )
    if loss is None:
        logger.warning(
            "The annotation resource '%s' of the collection '%s' is written as "
            "given: %s.",
            annotation.resource,
            collection,
            reason,
        )
        return

    loss.count += 1
    loss.reasons.add(reason)
    logger.debug(
        "The annotation resource '%s' is written as given rather than as '%s': %s.",
        annotation.resource,
        normalized,
        reason,
    )


def _resource_for_cvterm(annotation: Annotation) -> str:
    """Get the resource an annotation is written into a CVTerm with.

    pymetadata canonicalizes a resource to an identifiers.org URL of its
    collection and term, which is what should be written:
    `urn:miriam:chebi:CHEBI%3A33699` and `chebi/CHEBI:12965` become
    `https://identifiers.org/CHEBI:33699` and
    `https://identifiers.org/CHEBI:12965`, and a collection the
    identifiers.org registry does not know keeps the classic form,
    `https://identifiers.org/sabiork/1406` for
    `http://identifiers.org/sabiork/1406`.

    What is left is the resource which is malformed to begin with: pymetadata
    parses a collection and no term from `urn:miriam:chebi` and `chebi/`, so
    there is no canonical resource, and it parses an empty collection from
    `urn:miriam::1406`, whose canonical resource
    `https://identifiers.org//1406` no longer reads as an identifiers.org
    resource. Neither can be written without changing what the model
    definition said.

    The canonical resource is therefore written only when parsing it again
    yields the same collection and term as the resource given, which is what
    it means for the canonicalization to have lost nothing. Otherwise the
    resource is written exactly as given, and the loss is reported by
    `_record_loss`.

    Args:
        annotation: the annotation to write

    Returns:
        the resource to write into the CVTerm
    """
    normalized: str | None = annotation.resource_normalized
    if normalized == annotation.resource:
        return annotation.resource

    reason: str | None
    if normalized is None:
        reason = _NO_TERM
    else:
        reason = _reparse_loss(annotation, normalized)
        if reason is None:
            return normalized

    _record_loss(annotation, normalized, reason)
    return annotation.resource


def _reparse_loss(annotation: Annotation, normalized: str) -> str | None:
    """Say what the canonical resource of an annotation loses.

    A canonical resource loses nothing if parsing it again gives the
    collection and the term the annotation was parsed into. The second parse
    is a probe rather than an annotation of its own, so it does not validate:
    validating it would report the canonical resource as an invalid
    annotation, which is neither news to the user nor something they wrote.

    pymetadata refuses a resource which is not a non-empty string, which the
    canonical resource of an annotation always is; the refusal is caught
    anyway, so that such a resource is written as given rather than ending
    the annotation of the model.

    The reasons are constants rather than composed messages, so that nothing
    is formatted for a resource whose report is a counter or a debug record
    which is filtered out.

    Args:
        annotation: the annotation whose resource was canonicalized
        normalized: the canonical resource

    Returns:
        why the canonical resource cannot be written, `None` if it loses
        nothing
    """
    reparsed = _parse_collection_term(annotation.qualifier, normalized)
    if reparsed is None:
        return _NOT_PARSED_AGAIN
    if reparsed == (annotation.collection, annotation.term):
        return None
    return _DROPPED_COLLECTION


@lru_cache(maxsize=4096)
def _parse_collection_term(
    qualifier: BQB | BQM, resource: str
) -> tuple[str | None, str | None] | None:
    """Parse the collection and the term of a resource, without validating it.

    A model annotates thousands of elements with the resources of a handful
    of collections, often with the same term, and parsing is the expensive
    part of writing an annotation, so the parse of a resource is cached.

    Args:
        qualifier: the qualifier of the annotation
        resource: the resource to parse

    Returns:
        the collection and the term, `None` if pymetadata refuses the resource
    """
    try:
        parsed = Annotation(qualifier=qualifier, resource=resource, validate=False)
    except ValueError:
        return None
    return parsed.collection, parsed.term


def annotate_sbml(
    source: Path | str, annotations_path: Path, filepath: Path
) -> libsbml.SBMLDocument:
    """Annotate a given SBML file with the provided annotations.

    :param source: SBML to annotation
    :param annotations_path: external file with annotations
    :param filepath: annotated SBML file
    :return: annotated SBMLDocument
    """
    doc: libsbml.SBMLDocument = read_sbml(source=source)

    # annotate
    if not is_file(annotations_path):
        raise OSError(f"Annotation file does not exist: {annotations_path}")
    external_annotations = ModelAnnotator.read_annotations(
        annotations_path, file_format="*"
    )
    doc = annotate_sbml_doc(doc, external_annotations)

    # write annotated sbml
    write_sbml(doc, filepath=filepath)

    console.print(
        Text.assemble(("Annotated SBML", "bold"), " written to ", path_text(filepath))
    )
    return doc


def annotate_sbml_doc(
    doc: libsbml.SBMLDocument, external_annotations: list[ExternalAnnotation]
) -> libsbml.SBMLDocument:
    """Annotates given SBML document using the annotations file.

    :param doc: SBMLDocument
    :param external_annotations: ModelAnnotations
    :return: annotated SBMLDocument
    """
    annotator = ModelAnnotator(doc, external_annotations)
    annotator.annotate_model()
    return doc


class ExternalAnnotation:
    """Class for handling SBML annotations defined in external source.

    This corresponds to a single entry in the external annotation file.
    Allows to handle more complex annotation scenarios, e.g. patterns for
    identifiers.

    The columns are:
        pattern
        sbml_type
        annotation_type
        qualifier
        resource
        name
    """

    # allowed SBML types for annotation
    _sbml_types = frozenset(
        [
            "document",
            "model",
            "unit",
            "reaction",
            "transporter",
            "species",
            "compartment",
            "parameter",
            "rule",
            "fbc:geneproduct",
        ]
    )
    _annotation_types = frozenset(["rdf", "formula", "charge"])

    def __init__(self, d: dict[str, Any]):
        """Initialize ExternalAnnotation.

        Args:
            d: one row of the annotation file, `pattern`, `sbml_type`,
                `annotation_type` and `resource` are required, `qualifier` and
                `name` are optional.

        Raises:
            KeyError: if a required column is missing
            ValueError: if a value is not one of the supported choices
        """
        self.d = d
        self.pattern: str = str(d["pattern"])
        self.sbml_type: str = str(d["sbml_type"]).lower()
        self.annotation_type: str = str(d["annotation_type"]).lower()
        self.resource: str = str(d["resource"])
        self.name: str | None = d.get("name") or None

        # only an rdf annotation carries a qualifier
        self.qualifier: BQB | BQM | None = None
        if self.annotation_type == "rdf":
            qualifier = d.get("qualifier")
            self.qualifier = ExternalAnnotation._parse_qualifier_str(
                str(qualifier).upper() if qualifier else None
            )

        self.check()

    @staticmethod
    def _parse_qualifier_str(qualifier: str | None) -> BQB | BQM:
        if qualifier is None:
            raise ValueError("Qualifier must be provided.")

        if not qualifier.startswith("BQ"):
            raise ValueError(f"Qualifier must start with BQM_ or BQB_: '{qualifier}'")
        if qualifier.startswith("BQM_"):
            return BQM[qualifier[4:]]
        return BQB[qualifier[4:]]

    def check(self) -> None:
        """Check for valid choices.

        :raise: ValueError
        """
        if self.sbml_type not in self._sbml_types:
            raise ValueError(
                f"Invalid sbml_type '{self.sbml_type}'. "
                f"Supported types are '{self._sbml_types}'\n"
                f"{self.d}"
            )
        if self.annotation_type not in self._annotation_types:
            raise ValueError(
                f"Invalid annotation_type '{self.annotation_type}'. "
                f"Supported types are '{self._annotation_types}'\n"
                f"{self.d}"
            )

    def __str__(self) -> str:
        """Convert to string."""
        return str(self.d)


class ModelAnnotator:
    """Helper class for annotating SBML models."""

    def __init__(
        self, doc: libsbml.SBMLDocument, annotations: Iterable[ExternalAnnotation]
    ):
        """Initialize ModelAnnotator.

        :param doc: SBMLDocument
        :param annotations: iterable of ModelAnnotation
        :raises ValueError: if the document has no model, whose elements the
            annotations are for
        """
        self.doc = doc
        model: libsbml.Model | None = doc.getModel()
        if model is None:
            raise ValueError("SBML without a model cannot be annotated.")
        self.model: libsbml.Model = model
        self.annotations = annotations

        # prepare dictionary for lookup of ids
        self.id_dict = self._get_ids_from_model()

    def annotate_model(self) -> None:
        """Annotate the model with the given annotations.

        This annotates a whole document, so a resource which cannot be
        canonicalized is reported once for its collection rather than once
        for every element it is written on, see `collect_resource_losses`.
        """
        # writes all annotations
        with collect_resource_losses():
            for a in self.annotations:
                pattern = a.pattern
                if a.sbml_type == "document":
                    elements = [self.doc]
                else:
                    # lookup of allowed ids for given sbmlutils type
                    ids = self.id_dict.get(a.sbml_type, None)
                    elements = []
                    if ids:
                        # find the subset of ids matching the pattern
                        pattern_ids = ModelAnnotator._get_matching_ids(ids, pattern)
                        if not pattern_ids:
                            logger.warning(
                                "No SBML objects found matching SId annotation "
                                "pattern: '%s'",
                                pattern,
                            )
                        elements = ModelAnnotator._elements_from_ids(
                            self.model, pattern_ids, sbml_type=a.sbml_type
                        )

                self._annotate_elements(elements, a)

    def _get_ids_from_model(self) -> dict[str, list[str]]:
        """Create dictionary of ids for given model for lookup.

        :return:
        """
        id_dict = {}
        id_dict["model"] = [self.model.getId()]

        lof = self.model.getListOfUnitDefinitions()
        if lof:
            id_dict["unit"] = [item.getId() for item in lof]

        lof = self.model.getListOfCompartments()
        if lof:
            id_dict["compartment"] = [item.getId() for item in lof]

        lof = self.model.getListOfSpecies()
        if lof:
            id_dict["species"] = [item.getId() for item in lof]

        lof = self.model.getListOfParameters()
        if lof:
            id_dict["parameter"] = [item.getId() for item in lof]

        lof = self.model.getListOfReactions()
        if lof:
            id_dict["reaction"] = [item.getId() for item in lof]

        lof = self.model.getListOfRules()
        if lof:
            id_dict["rule"] = [item.getVariable() for item in lof]

        lof = self.model.getListOfEvents()
        if lof:
            id_dict["event"] = [item.getId() for item in lof]

        fbc_model = self.model.getPlugin("fbc")
        if fbc_model is not None:
            lof = fbc_model.getListOfGeneProducts()
            if lof:
                id_dict["fbc:geneproduct"] = [item.getId() for item in lof]

        return id_dict

    @staticmethod
    def _get_matching_ids(ids: Iterable[str], pattern: str) -> list[str]:
        """Ids matching the regular expression."""
        return [s for s in ids if re.match(pattern, s)]

    @staticmethod
    def _elements_from_ids(
        model: libsbml.Model, sbml_ids: Iterable[str], sbml_type: str | None = None
    ) -> list[libsbml.SBase]:
        """Get list of SBML elements from given ids.

        :param model: SBML model
        :param sbml_ids: SBML SIds
        :param sbml_type: type of SBML objects
        :return:
        """
        elements = []
        for sid in sbml_ids:
            if sbml_type == "rule":
                e = model.getRuleByVariable(sid)
            elif sbml_type == "unit":
                e = model.getUnitDefinition(sid)
            else:
                # returns the first element with id
                # FIXME: this is very slow in a loop, better solution required via
                e = model.getElementBySId(sid)
            if e is None:
                if sid == model.getId():
                    e = model
                else:
                    logger.warning("Element not found for sid: '%s'.", sid)
                    continue
            elements.append(e)
        return elements

    def _annotate_elements(
        self, elements: Iterable[libsbml.SBase], ex_a: ExternalAnnotation
    ) -> None:
        """Annotate given elements with annotation.

        :param elements: SBase elements to annotate
        :param ex_a: annotation
        :return:
        """
        for e in elements:
            if ex_a.annotation_type == "rdf":
                if ex_a.qualifier is None:
                    raise ValueError(f"An rdf annotation needs a qualifier: {ex_a}")
                annotation = Annotation(
                    qualifier=ex_a.qualifier,
                    resource=ex_a.resource,
                )
                ModelAnnotator.annotate_sbase(e, annotation)

                # write SBO terms based on the SBO RDF
                if annotation.collection == "sbo":
                    e.setSBOTerm(annotation.term)

            elif ex_a.annotation_type in ["formula", "charge"]:
                # via fbc species plugin, so check that species first
                if ex_a.sbml_type != "species":
                    logger.error(
                        "Chemical formula or Charge can only be set on species."
                    )
                else:
                    s = self.model.getSpecies(e.getId())
                    splugin = s.getPlugin("fbc")
                    if splugin is None:
                        logger.error(
                            "FbcSpeciesPlugin does not exist, add "
                            "`packages=['Package.FBC']` "
                            "to model definition."
                        )
                    else:
                        if ex_a.annotation_type == "formula":
                            splugin.setChemicalFormula(ex_a.resource)
                        elif ex_a.annotation_type == "charge":
                            splugin.setCharge(int(ex_a.resource))
            else:
                raise ValueError(
                    f"Annotation type not supported: '{ex_a.annotation_type}'"
                )

    @staticmethod
    def get_SBMLQualifier(qualifier_str: str, qualifier_type: str) -> str:
        """Lookup of SBMLQualifier for given qualifier string.

        :param qualifier_type: BQB or BQM
        :return: SBML qualifier string
        """
        if qualifier_str not in libsbml.__dict__:
            raise ValueError(f"Qualifier not supported: {qualifier_str}")

        qtype = libsbml.__dict__.get(qualifier_str)

        qualifier: str
        if qualifier_type == "BQB":
            qualifier = str(libsbml.BiolQualifierType_toString(qtype))
        elif qualifier_type == "BQM":
            qualifier = str(libsbml.ModelQualifierType_toString(qtype))
        return qualifier

    @staticmethod
    def annotate_sbase(sbase: libsbml.SBase, annotation: Annotation) -> None:
        """Annotate SBase based on given annotation data.

        :param sbase: libsbml.SBase
        :param annotation: Annotation
        :return:
        """
        qualifier, resource = (
            annotation.qualifier.value,
            _resource_for_cvterm(annotation),
        )
        cv: libsbml.CVTerm = libsbml.CVTerm()

        # set correct type of qualifier
        if isinstance(qualifier, str):
            if qualifier.startswith("BQB"):
                cv.setQualifierType(libsbml.BIOLOGICAL_QUALIFIER)

                sbml_qualifier = ModelAnnotator.get_SBMLQualifier(qualifier, "BQB")
                success = check(
                    cv.setBiologicalQualifierType(sbml_qualifier),
                    f"Set biological qualifier: '{sbml_qualifier}'",
                )
                if not success:
                    logger.error(
                        "Could not set biological qualifier '%s' for '%s'.",
                        qualifier,
                        sbase,
                    )
            elif qualifier.startswith("BQM"):
                cv.setQualifierType(libsbml.MODEL_QUALIFIER)
                sbml_qualifier = ModelAnnotator.get_SBMLQualifier(qualifier, "BQM")
                success = check(
                    cv.setModelQualifierType(sbml_qualifier),
                    f"Set model qualifier: '{sbml_qualifier}'",
                )
                if not success:
                    logger.error(
                        "Could not set model qualifier '%s' for '%s'.", qualifier, sbase
                    )
            else:
                logger.error("Unsupported qualifier: '%s' for '%s'.", qualifier, sbase)
        else:
            msg = (
                f"qualifier is not a string, but: '{qualifier}' of type "
                f"'{type(qualifier)}' for '{sbase}'."
            )
            logger.error(msg)
            raise ValueError(msg)

        success = check(cv.addResource(resource), f"Add resource: '{resource}'.")
        if not success:
            logger.error("Could not add resource: %s for '%s'.", resource, sbase)

        # meta id has to be set
        if not sbase.isSetMetaId():
            sbase.setMetaId(utils.create_metaid(sbase))

        success = check(sbase.addCVTerm(cv), f"Add cvterm: '{cv}'.")

        if not success:
            logger.error(
                "Annotation RDF for CVTerm '%s' could not be written for '%s'.",
                cv,
                sbase,
            )
            logger.error(libsbml.OperationReturnValue_toString(success))
            logger.error("%s, %s, %s", sbase, qualifier, resource)

    # --- File IO ---

    @staticmethod
    def read_annotations_df(file_path: Path, file_format: str = "*") -> pd.DataFrame:
        """Read annotations from given file into DataFrame.

        Supports "xlsx", "tsv", "csv", "json", "*"

        :param file_path: either path to file, or data in dict format
        :param file_format: annotation file format
        :return: pandas.DataFrame
        """
        file_extension = Path(file_path).suffix
        if file_format == "*":
            file_format = file_extension[1:]  # remove leading dot

        formats = ["xlsx", "tsv", "csv", "json"]
        if file_format not in formats:
            raise OSError(
                f"Annotation format '{file_format}' not in supported formats: "
                f"'{formats}'"
            )

        if file_extension != ("." + file_format):
            logger.warning(
                "format '%s' not matching file extension '%s' for file_path '%s'",
                file_format,
                file_extension,
                file_path,
            )

        # pandas takes a tenth of a second to import, only reading a file needs it
        import pandas as pd

        if file_format == "tsv":
            df = pd.read_csv(file_path, sep="\t", comment="#", skip_blank_lines=True)
        elif file_format == "csv":
            df = pd.read_csv(file_path, sep=",", comment="#", skip_blank_lines=True)
        elif file_format == "json":
            df = pd.read_json(file_path)
        elif file_format == "xlsx":
            df = pd.read_excel(file_path, comment="#", engine="openpyxl")

        return df.dropna(axis="index", how="all")

    @staticmethod
    def read_annotations(
        file_path: Path, file_format: str = "*"
    ) -> list[ExternalAnnotation]:
        """Read annotations from given file into DataFrame.

        Supports "xlsx", "tsv", "csv", "json", "*"

        :param file_path: either path to file, or data in dict format
        :param file_format: annotation file format
        :return: list of annotation objects
        """
        df = ModelAnnotator.read_annotations_df(
            file_path=file_path, file_format=file_format
        )
        entries = df.to_dict("records")
        return [ExternalAnnotation(entry) for entry in entries]
