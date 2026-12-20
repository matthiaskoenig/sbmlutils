"""Check stored annotation values, match scope and spreadsheet diagnostics."""

from collections.abc import Iterator
from pathlib import Path
from unittest.mock import patch

import libsbml
import pytest
from openpyxl import Workbook

from sbmlutils.factory import Model, Parameter, create_model
from sbmlutils.io import read_sbml
from sbmlutils.metadata.annotator import (
    ModelAnnotator,
    annotate_sbml_doc,
)
from sbmlutils.metadata.validator import validate_sbml_annotations
from sbmlutils.native import use_python, use_rust
from sbmlutils.validation import ConstructionError


@pytest.mark.parametrize("suffix", ["csv", "tsv", "xlsx"])
def test_table_strings_survive_round_trip(tmp_path: Path, suffix: str) -> None:
    """An ID named NA, fragments and leading zeros are all literal text."""
    uri = "https://example.org/ref#foo"
    rows = [
        ["# comments before the header"],
        ["pattern", "sbml_type", "annotation_type", "qualifier", "resource", "name"],
        ["NA", "parameter", "rdf", "BQB_IS", uri, "0001"],
        [],
        ["# a comment in the data"],
        ["^k$", "parameter", "rdf", "BQB_IS", "pubmed/123", ""],
    ]
    table = tmp_path / f"rows.{suffix}"
    if suffix == "xlsx":
        workbook = Workbook()
        sheet = workbook.active
        assert sheet is not None
        for fields in rows:
            sheet.append(fields)
        workbook.save(table)
    else:
        separator = "," if suffix == "csv" else "\t"
        table.write_text("\n".join(separator.join(fields) for fields in rows))
    first, second = ModelAnnotator.read_annotations(table)
    assert (first.pattern, first.resource, first.name) == ("NA", uri, "0001")
    assert (second.name, second.row_number) == (None, 6)

    source = Model(
        "m",
        metaId="meta_NA",
        parameters=[
            Parameter("NA", 1, unit="dimensionless"),
            Parameter("k", 2, unit="dimensionless"),
        ],
    )
    for backend in (use_python, use_rust):
        path = tmp_path / f"{backend.__name__}.xml"
        with backend() as session:
            create_model(source, path, annotations=table, raise_on_error=True)
        if session is not None:
            assert session.writes == 1, session.fallbacks
        doc = read_sbml(path)
        parameter = doc.getModel().getParameter("NA")
        assert parameter.getMetaId() == "meta_NA_1"
        assert parameter.getCVTerm(0).getResourceURI(0) == uri
        assert doc.getModel().getParameter("k").getNumCVTerms() == 1


@pytest.mark.parametrize(
    ("target", "resource", "error"),
    [
        ("transporter", "H2O", "reaction"),
        ("species", "", "resource"),
        ("species", "???", "chemical formula"),
    ],
)
def test_bad_row_identifies_source(
    tmp_path: Path, target: str, resource: str, error: str
) -> None:
    """Count blank lines and whole comments when pointing back to an input row."""
    table = tmp_path / "rows.csv"
    table.write_text(
        "pattern,sbml_type,annotation_type,resource\n\n# entries\n"
        f"^S$,{target},formula,{resource}\n"
    )
    with pytest.raises(ValueError, match=f"rows.csv, row 4.*{error}"):
        ModelAnnotator.read_annotations(table)


def test_matching_uses_index_only_for_exact_sids() -> None:
    """A missing or present anchored literal should never iterate the keys."""

    class Index(dict[str, int]):
        def __iter__(self) -> Iterator[str]:
            raise AssertionError("linear scan for an exact SId")

    index = Index(S=0, S1=1)
    match = ModelAnnotator._get_matching_ids
    assert match(index, "^S$") == ["S"]
    assert match(index, "^s$") == []
    ids = {"S": 0, "S1": 1}
    assert match(ids, "^S") == ["S", "S1"]
    assert match(ids, r"^S\d$") == ["S1"]


def test_event_annotation_and_missed_row(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Events are addressable and missed targets identify the originating row."""
    doc = libsbml.SBMLDocument(3, 2)
    model = doc.createModel()
    model.createEvent().setId("switch")
    table = tmp_path / "rows.csv"
    table.write_text(
        "pattern,sbml_type,annotation_type,qualifier,resource\n"
        "^switch$,event,rdf,BQB_IS,pubmed/123\n"
        "^missing$,parameter,rdf,BQB_IS,pubmed/456\n"
    )
    annotate_sbml_doc(doc, ModelAnnotator.read_annotations(table))
    restored = libsbml.readSBMLFromString(libsbml.writeSBMLToString(doc))
    assert restored.getModel().getEvent(0).getNumCVTerms() == 1
    assert "0 objects (row 3, parameter, pattern '^missing$')" in caplog.text


def test_annotation_validation_includes_document() -> None:
    """Validate the root without relying on a downloaded registry."""
    doc = libsbml.SBMLDocument(3, 2)
    doc.createModel().setId("m")
    clean = validate_sbml_annotations(libsbml.writeSBMLToString(doc))
    assert clean.empty
    assert list(clean.columns) == ["id", "object", "name", "resource"]
    doc.setMetaId("root")
    term = libsbml.CVTerm(libsbml.BIOLOGICAL_QUALIFIER)
    term.setBiologicalQualifierType(libsbml.BQB_IS)
    uri = "https://identifiers.org/pubmed:xyz"
    term.addResource(uri)
    doc.addCVTerm(term)
    with patch(
        "sbmlutils.metadata.validator.RDFAnnotation.validate", return_value=False
    ):
        result = validate_sbml_annotations(libsbml.writeSBMLToString(doc))
    assert result["resource"].tolist() == [uri]
    assert result["object"].tolist() == ["SBMLDocument"]


def test_strict_annotation_miss_preserves_prior_file(tmp_path: Path) -> None:
    """An unmatched pattern gives a useful row and protects existing output."""
    table = tmp_path / "rows.csv"
    table.write_text(
        "pattern,sbml_type,annotation_type,qualifier,resource\n"
        "^absent$,parameter,rdf,BQB_IS,pubmed/123\n"
    )
    output = tmp_path / "m.xml"
    output.write_text("original")
    for mode in (use_python, use_rust):
        with mode(), pytest.raises(ConstructionError) as error:
            create_model(Model("m"), output, annotations=table, strict=True)
        finding = error.value.diagnostics[0]
        assert finding.code == "annotation_no_match"
        assert finding.example == "row 2, parameter, pattern '^absent$'"
        assert output.read_text() == "original"
