"""Apply annotations from a CSV or Excel table to an SBML model.

Each row selects a type of element and a pattern for its identifier. Use
`annotate_sbml` for files or `annotate_sbml_doc` for a libSBML document.
"""

from __future__ import annotations

import csv
import json
import logging
import re
from collections.abc import Callable, Collection, Iterable
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pymetadata.core.annotation import RDFAnnotation as Annotation
from pymetadata.core.miriam import BQB, BQM
from rich.text import Text

from sbmlutils import utils
from sbmlutils._libsbml import libsbml
from sbmlutils.console import console, path_text
from sbmlutils.io.files import is_file
from sbmlutils.io.sbml import read_sbml, write_sbml
from sbmlutils.metadata import _require_tables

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


# A simple canonical path has no escaping or URL semantics to resolve. Leave
# percentages, trailing slashes, fragments and richer terms to pymetadata.
_SIMPLE_RESOURCE = re.compile(
    r"https://identifiers\.org/([A-Za-z0-9._-]+)([:/])([A-Za-z0-9._-]+)"
)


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
        if isinstance(qualifier, BQB | BQM) and (
            match := _SIMPLE_RESOURCE.fullmatch(resource)
        ):
            prefix, separator, term = match.groups()
            collection = prefix.lower()
            collection = Annotation.replaced_collections.get(collection, collection)
            if separator == ":":
                term = Annotation.shorten_compact_term(
                    term=f"{prefix}:{term}", collection=collection
                )
            return collection, term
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
    """Apply the rows in order and return the same document."""
    annotator = ModelAnnotator(doc, external_annotations)
    annotator.annotate_model()
    return doc


_EXACT_SID = re.compile(r"\^([A-Za-z_][A-Za-z_0-9]*)\$")
_TARGETS: dict[str, Callable[[libsbml.Model], Collection[libsbml.SBase]]] = {
    "model": lambda model: [model],
    "unit": lambda model: model.getListOfUnitDefinitions(),
    "compartment": lambda model: model.getListOfCompartments(),
    "species": lambda model: model.getListOfSpecies(),
    "parameter": lambda model: model.getListOfParameters(),
    "reaction": lambda model: model.getListOfReactions(),
    "rule": lambda model: model.getListOfRules(),
    "event": lambda model: model.getListOfEvents(),
    "fbc:geneproduct": lambda model: (
        plugin.getListOfGeneProducts() if (plugin := model.getPlugin("fbc")) else ()
    ),
}


class ExternalAnnotation:
    """One row in an annotation table.

    Use a regular expression in `pattern` to match several IDs at once.
    For example, `^S[0-9]+$` matches `S1` and `S20`, but skips `ATP`.
    """

    _sbml_types = frozenset({"document", *_TARGETS})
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
        self.row_number: int | None = None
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

        if not qualifier.startswith(("BQB_", "BQM_")):
            raise ValueError(f"Qualifier must start with BQM_ or BQB_: '{qualifier}'")
        if qualifier.startswith("BQM_"):
            return BQM[qualifier[4:]]
        return BQB[qualifier[4:]]

    def check(self) -> None:
        """Check for valid choices.

        :raise: ValueError
        """
        if self.sbml_type == "transporter":
            raise ValueError("Use sbml_type 'reaction' for a transport reaction.")
        if self.sbml_type not in self._sbml_types:
            raise ValueError(
                f"Invalid sbml_type '{self.sbml_type}'. "
                f"Supported types are '{self._sbml_types}'\n"
                f"{self.d}"
            )
        if not self.resource.strip() or self.d["resource"] is None:
            raise ValueError("A resource is required.")
        if self.sbml_type != "document" and (
            self.d["pattern"] is None or not self.pattern.strip()
        ):
            raise ValueError(
                "Use a pattern to select the target IDs, e.g. '.*' for all."
            )
        if self.annotation_type not in self._annotation_types:
            raise ValueError(
                f"Invalid annotation_type '{self.annotation_type}'. "
                f"Supported types are '{self._annotation_types}'\n"
                f"{self.d}"
            )

        if (
            self.annotation_type in {"formula", "charge"}
            and self.sbml_type != "species"
        ):
            raise ValueError("Formula and charge apply only to FBC species.")
        if (
            self.annotation_type == "formula"
            and not libsbml.FbcSpeciesPlugin.isWellFormedChemicalFormula(self.resource)
        ):
            raise ValueError(f"Invalid chemical formula {self.resource!r}")
        if self.annotation_type == "charge" and not re.fullmatch(
            r"[+-]?[0-9]+", self.resource.strip()
        ):
            raise ValueError(f"Expected an integer charge, got {self.resource!r}")

    def matching_ids(self, index: dict[str, Any]) -> list[str]:
        """Resolve this row against one target type and report missed IDs."""
        label = f"row {self.row_number}, " if self.row_number is not None else ""
        try:
            matches = ModelAnnotator._get_matching_ids(index, self.pattern)
        except re.error as exc:
            raise ValueError(
                f"Invalid annotation ({label}pattern {self.pattern!r}): {exc}"
            ) from exc
        if not matches:
            example = f"{label}{self.sbml_type}, pattern {self.pattern!r}"
            logger.warning("Annotation matched 0 objects (%s)", example)
            record_construction_diagnostic(
                "annotation_no_match",
                "Annotation matched 0 objects",
                example=example,
            )
        return matches

    def __str__(self) -> str:
        """Convert to string."""
        return str(self.d)


class ModelAnnotator:
    """Apply annotation rows to elements of a libSBML document."""

    def __init__(
        self, doc: libsbml.SBMLDocument, annotations: Iterable[ExternalAnnotation]
    ):
        """Select the document's model and the rows to apply.

        Raises:
            ValueError: If the document has no model.
        """
        self.doc = doc.getSBMLDocument() if isinstance(doc, libsbml.Model) else doc
        model: libsbml.Model | None = doc.getModel()
        if model is None:
            raise ValueError("SBML without a model cannot be annotated.")
        self.model = model
        self.annotations = annotations

    def _target_lists(self) -> dict[str, Collection[libsbml.SBase]]:
        """Keep IDs scoped to the element type selected by a row."""
        return {kind: targets(self.model) for kind, targets in _TARGETS.items()}

    @staticmethod
    def _target_id(element: libsbml.SBase) -> str:
        """Match rules by the variable they set, including in Level 3 Version 2."""
        if isinstance(element, libsbml.Rule):
            return element.getVariable()
        return element.getId()

    @property
    def id_dict(self) -> dict[str, list[str]]:
        """List the target IDs in document order, grouped by element type."""
        return {
            kind: [self._target_id(element) for element in elements]
            for kind, elements in self._target_lists().items()
            if elements
        }

    def annotate_model(self) -> None:
        """Apply each row to all matching elements, in table order.

        A rule and the parameter it sets can share the same target ID. Index
        each requested type separately and only for this pass, so a later
        pass sees edits to the document.
        """
        groups = self._target_lists()
        indices: dict[str, dict[str, libsbml.SBase]] = {}
        with collect_resource_losses(), utils.metaid_scope(self.doc):
            for row in self.annotations:
                kind = row.sbml_type
                if kind == "document":
                    self._annotate_elements([self.doc], row)
                    continue
                if kind not in indices:
                    index: dict[str, libsbml.SBase] = {}
                    for element in groups.get(kind, ()):
                        sid = self._target_id(element)
                        if sid or kind == "model":
                            index.setdefault(sid, element)
                    indices[kind] = index
                targets = indices[kind]
                matches = row.matching_ids(targets)
                self._annotate_elements((targets[sid] for sid in matches), row)

    @staticmethod
    def _get_matching_ids(ids: Iterable[str], pattern: str) -> list[str]:
        """Use the per-type index for exact SIds and preserve prefix regex semantics."""
        if isinstance(ids, dict) and (literal := _EXACT_SID.fullmatch(pattern)):
            sid = literal[1]
            return [sid] if sid in ids else []
        expression = re.compile(pattern)
        return [s for s in ids if expression.match(s)]

    def _annotate_elements(
        self, elements: Iterable[libsbml.SBase], ex_a: ExternalAnnotation
    ) -> None:
        """Apply one row to its matching elements."""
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
                plugin = e.getPlugin("fbc")
                if plugin is None:
                    raise ValueError(
                        f"Enable the FBC package to set {ex_a.annotation_type} on species {e.getId()!r}."
                    )
                status = (
                    plugin.setChemicalFormula(ex_a.resource)
                    if ex_a.annotation_type == "formula"
                    else plugin.setCharge(int(ex_a.resource))
                )
                if not check(status, f"Set {ex_a.annotation_type} on {e.getId()}"):
                    raise ValueError(
                        f"Cannot set {ex_a.annotation_type} on {e.getId()!r}."
                    )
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
        qtype = getattr(libsbml, qualifier_str, None)
        if qtype is None:
            raise ValueError(f"Qualifier not supported: {qualifier_str}")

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
            check(sbase.setMetaId(utils.create_metaid(sbase)), "Set annotation metaid")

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
        """Read literal annotation cells and retain the original row positions.

        Args:
            file_path: Path to an XLSX, CSV, TSV or JSON table.
            file_format: Format name or `*` to use the file extension.

        Returns:
            Annotation data. For spreadsheets, add two to the index to get the
            one-based row number, including the header and skipped comments.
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
        _require_tables(excel=file_format == "xlsx")
        import pandas as pd

        # Treat the cells as text. A URI can contain a fragment and valid
        # identifiers include NA. Only whole comment rows are ignored.
        if file_format == "json":
            with Path(file_path).open(encoding="utf-8-sig") as stream:
                return (
                    pd.DataFrame(json.load(stream), dtype=object)
                    .reset_index(drop=True)
                    .dropna(how="all")
                    .fillna("")
                )
        if file_format == "xlsx":
            sheet = pd.read_excel(
                file_path,
                header=None,
                engine="openpyxl",
                dtype=str,
                keep_default_na=False,
            )
            rows = sheet.values.tolist()
        else:
            with Path(file_path).open(encoding="utf-8-sig", newline="") as stream:
                rows = list(
                    csv.reader(stream, delimiter="\t" if file_format == "tsv" else ",")
                )
        header: list[str] | None = None
        records: list[list[str]] = []
        indices: list[int] = []
        for number, row in enumerate(rows, start=1):
            if not any(cell.strip() for cell in row) or row[0].lstrip().startswith("#"):
                continue
            if header is None:
                header = row
                continue
            if len(row) > len(header):
                raise ValueError(f"Too many fields in annotation row {number}")
            records.append(row + [""] * (len(header) - len(row)))
            indices.append(number - 2)
        return pd.DataFrame(records, columns=header, index=indices)

    @staticmethod
    def read_annotations(
        file_path: Path, file_format: str = "*"
    ) -> list[ExternalAnnotation]:
        """Return checked rows in table order, with the input row on errors."""
        df = ModelAnnotator.read_annotations_df(
            file_path=file_path, file_format=file_format
        )
        result: list[ExternalAnnotation] = []
        is_json = file_format == "json" or (
            file_format == "*" and Path(file_path).suffix == ".json"
        )
        for index, entry in zip(df.index, df.to_dict("records"), strict=True):
            number = int(index) + (1 if is_json else 2)
            try:
                row = ExternalAnnotation(entry)
            except (KeyError, ValueError) as exc:
                raise ValueError(
                    f"Invalid annotation in {file_path}, row {number}: {exc}"
                ) from exc
            row.row_number = number
            result.append(row)
        return result
