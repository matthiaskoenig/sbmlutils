"""Test annotation validation and its printed report."""

from pathlib import Path

import pytest

from sbmlutils.metadata.validator import (
    _print_invalid_annotations,
    validate_sbml_annotations,
)
from sbmlutils.native import use_rust


def test_valid_annotations_are_one_line(capsys: pytest.CaptureFixture[str]) -> None:
    """A model without invalid annotations is reported in one printed line."""
    _print_invalid_annotations(Path("model.xml"), [])
    out = capsys.readouterr().out
    assert out.strip() == "annotations valid model.xml"


def test_invalid_annotations_are_a_table(capsys: pytest.CaptureFixture[str]) -> None:
    """Invalid annotations are printed as a table, brackets as they are."""
    _print_invalid_annotations(
        "<sbml/>",
        [
            {
                "id": "glc",
                "object": "Species",
                "name": "glucose [ext]",
                "resource": "https://identifiers.org/chebi/x",
            }
        ],
    )
    out = capsys.readouterr().out
    assert "1 invalid annotation(s) in SBML string" in out
    assert "glucose [ext]" in out
    assert "https://identifiers.org/chebi/x" in out


def test_qual_annotation_resources(tmp_path: Path) -> None:
    """Check all resources in a labelled bag using only the Rust reader."""
    source = tmp_path / "labels.xml"
    source.write_text(
        """<sbml xmlns="http://www.sbml.org/sbml/level3/version1/core" level="3" version="1"
        xmlns:q="http://www.sbml.org/sbml/level3/version1/qual/version1"
        xmlns:r="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
        xmlns:b="http://biomodels.net/biology-qualifiers/" q:required="true">
        <model id="m"><q:listOfQualitativeSpecies>
          <q:qualitativeSpecies metaid="s" q:id="S" q:name="Example">
            <annotation><r:RDF><r:Description r:about="#s">
              <b:is><r:Bag>
                <r:li r:resource="https://identifiers.org/uniprot:P19838"/> # valid
                <r:li r:resource="https://identifiers.org/uniprot:INVALID-ID"/> # invalid
              </r:Bag></b:is>
            </r:Description></r:RDF></annotation>
          </q:qualitativeSpecies>
        </q:listOfQualitativeSpecies></model></sbml>""",
        encoding="utf-8",
    )
    with use_rust(allow_fallback=False) as session:
        result = validate_sbml_annotations(source)
        assert session.reads == 1
        assert session.fallbacks == []
    assert result.to_dict(orient="records") == [
        {
            "id": "S",
            "object": "QualitativeSpecies",
            "name": "Example",
            "resource": "https://identifiers.org/uniprot:INVALID-ID",
        }
    ]
