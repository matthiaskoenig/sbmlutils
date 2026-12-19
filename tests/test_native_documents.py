"""Rebuild package content with the optional native document API."""

from pathlib import Path

import libsbml
import pytest
from structural import structural_diff

from sbmlutils.factory import (
    AssignmentRule,
    Model,
    Parameter,
    UnitDefinition,
    create_model,
)
from sbmlutils.io import files, read_sbml
from sbmlutils.native import _core, build_document, decode_document, use_rust
from sbmlutils.reaction_equation import ReactionEquation
from sbmlutils.resources import SBML_TESTSUITE_DIR
from sbmlutils.validation import SBMLValidationError

try:
    core = _core(extended=True)
except ImportError:
    pytest.skip("Requires the 0.2 document operations", allow_module_level=True)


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
def test_package_suite() -> None:
    """Exercise all semantic comp, distrib and FBC cases and local fixtures."""
    from scripts.package_report import fixtures, testsuite_cases

    cases = testsuite_cases(SBML_TESTSUITE_DIR / "semantic")
    assert cases
    for _, path in cases + fixtures():
        check_package(path)
