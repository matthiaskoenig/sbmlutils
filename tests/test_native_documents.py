"""Rebuild package content with the optional native document API."""

from pathlib import Path
from unittest.mock import patch

import libsbml
import pytest
from structural import structural_diff
from test_roundtrip import SEMANTIC_DIR, requires_testsuite

from sbmlutils.factory import (
    AssignmentRule,
    Model,
    Parameter,
    UnitDefinition,
    create_model,
)
from sbmlutils.io import files, read_sbml
from sbmlutils.native import (
    _core,
    build_document,
    decode_document,
    use_python,
    use_rust,
)
from sbmlutils.parser import sbml_to_model
from sbmlutils.reaction_equation import ReactionEquation
from sbmlutils.validation import PreservationError, SBMLValidationError

try:
    core = _core(extended=True)
except ImportError:
    pytest.skip("Requires the 0.2 document operations", allow_module_level=True)


def test_automatic_roundtrip_and_python_override(tmp_path: Path) -> None:
    """Normal imports use Rust for compatible files and keep authoring hints."""
    path = tmp_path / "model.xml.gz"
    output = tmp_path / "edited.xml"
    model = Model(
        "m",
        notes="**Model**",
        parameters=[Parameter("x", 1, unit="dimensionless", notes="A & B")],
    )
    with (
        patch.object(core, "build", wraps=core.build) as build,
        patch.object(core, "decode_document", wraps=core.decode_document) as decode,
    ):
        create_model(model, path, validate=False)
        build.assert_called_once()
        build.reset_mock()
        with use_python():
            reference = sbml_to_model(path)
            decode.assert_not_called()
            with use_rust() as session:
                assert sbml_to_model(path).sid == "m"
            assert session.reads == 1
            create_model(reference, output, validate=False)
            build.assert_not_called()
        parsed = sbml_to_model(path)
        assert decode.call_count == 2
        assert parsed.notes == reference.notes
        assert parsed.parameters[0].notes == reference.parameters[0].notes
        assert parsed.preservation_diagnostics == reference.preservation_diagnostics
        assert parsed.preservation_diagnostics[0].code == "document_metadata"
        parsed.parameters[0].value = 42
        create_model(parsed, output, raise_on_error=True)
        build.assert_called_once()
        with pytest.raises(PreservationError):
            sbml_to_model(output, strict_preservation=True)

    doc = read_sbml(output)
    assert "<strong>Model</strong>" in doc.getModel().getNotesString()
    param = doc.getModel().getParameter("x")
    assert param.getValue() == 42
    assert "A &amp; B" in param.getNotesString()


def test_automatic_expressions_and_fallback() -> None:
    """The same factory API accepts both native expressions and Pint aliases."""
    with (
        patch.object(core, "parse_equation", wraps=core.parse_equation) as equation,
        patch.object(core, "parse_unit", wraps=core.parse_unit) as unit,
    ):
        doc = libsbml.SBMLDocument(3, 2)
        model = doc.createModel()
        with use_python():
            ReactionEquation.from_str("2 A => B")
            UnitDefinition("t", "1/min").create_sbml(model)
        equation.assert_not_called()
        unit.assert_not_called()
        assert ReactionEquation.from_str("2 A => B").reactants[0].stoichiometry == 2
        UnitDefinition("rate", "1/min").create_sbml(model)
        equation.assert_called_once_with("2 A => B")
        unit.assert_called_once_with("1/min")
        assert model.getUnitDefinition("rate").getUnit(0).getMultiplier() == 60
        UnitDefinition("length", "inch").create_sbml(model)
        assert model.getUnitDefinition("length").getUnit(
            0
        ).getMultiplier() == pytest.approx(0.0254)


def test_notes_do_not_hide_annotation_fallback() -> None:
    """A portable annotation must still produce a Python CV term."""
    xml = build_document(
        {
            "id": "m",
            "meta_id": "meta_m",
            "extensions": {
                "notes": '<notes><body xmlns="http://www.w3.org/1999/xhtml"><p>Text</p></body></notes>',
                "cv_terms": [
                    {
                        "qualifier": "bqbiol:is",
                        "resources": ["https://identifiers.org/chebi:15377"],
                    }
                ],
            },
        }
    )
    with use_rust() as session:
        parsed = sbml_to_model(xml)
    assert session.reads == 0
    assert session.fallbacks
    assert parsed.annotations
    assert parsed.notes
    assert "Text" in parsed.notes


def test_build_and_modify_document(tmp_path: Path) -> None:
    """Check that the new API applies validation and retains RDF and XHTML."""
    term = "https://identifiers.org/chebi:15377"
    xml = build_document(
        {
            "id": "network",
            "parameters": [
                {
                    "id": "k",
                    "meta_id": "meta_k",
                    "units": "dimensionless",
                    "value": 1,
                    "extensions": {
                        "cv_terms": [{"qualifier": "bqbiol:is", "resources": [term]}],
                        "notes": '<notes><body xmlns="http://www.w3.org/1999/xhtml"><p>Water &amp; salt</p></body></notes>',
                    },
                }
            ],
        }
    )
    path = tmp_path / "source.xml.gz"
    files.write_text(path, xml)
    data = decode_document(path)
    data["parameters"][0]["value"] = 4
    updated = build_document(data)
    doc = libsbml.readSBMLFromString(updated)
    p = doc.getModel().getParameter("k")
    assert p.getValue() == 4
    assert p.getCVTerm(0).getResourceURI(0) == term
    assert "Water &amp; salt" in p.getNotesString()
    assert files.read_text(path) == xml
    data["parameters"].append({"id": "k"})
    with pytest.raises(SBMLValidationError):
        build_document(data)


def test_factory_expressions(tmp_path: Path) -> None:
    """Read the actual serialized formula, including a symbol shadowing pi."""
    if not hasattr(_core(), "formula_mathml"):
        pytest.skip("Selected simulation bindings predate 0.2")
    with use_rust() as session:
        eq = ReactionEquation.from_str("2 A + nu B <=> C [E]")
        model = Model(
            sid="named",
            units=[UnitDefinition("per_min", "1/min")],
            parameters=[Parameter("pi", 2), Parameter("y", 0, constant=False)],
            rules=[AssignmentRule(variable="y", value="pi + 1")],
        )
        path = tmp_path / "named.xml"
        create_model(model, path, sbml_version=2, validate=False)
    assert session.writes == 1
    assert not session.fallbacks
    assert eq.reversible
    assert eq.modifiers[0].species == "E"
    assert eq.reactants[1].sid == "nu"
    assert eq.reactants[1].stoichiometry is None
    doc = read_sbml(path)
    assert doc.getModel().getRule(0).getMath().getChild(0).getType() == libsbml.AST_NAME
    unit = doc.getModel().getUnitDefinition("per_min").getUnit(0)
    assert unit.getKind() == libsbml.UNIT_KIND_SECOND
    assert unit.getExponent() == -1
    assert unit.getMultiplier() == 60


def check_package(path: Path) -> None:
    """Compare package attributes independently of the portable projection."""
    xml = files.read_text(path)
    definition = decode_document(xml)
    updated = build_document(definition, validate=False)
    assert decode_document(updated) == definition, path
    before = libsbml.readSBMLFromString(xml)
    after = libsbml.readSBMLFromString(updated)
    assert not structural_diff(before, after), path


@pytest.mark.sbml_testsuite
@requires_testsuite
def test_package_suite() -> None:
    """Exercise all semantic comp, distrib and FBC cases and local fixtures."""
    from scripts.package_report import fixtures, testsuite_cases

    cases = testsuite_cases(SEMANTIC_DIR)
    assert cases
    for _, path in cases + fixtures():
        check_package(path)
