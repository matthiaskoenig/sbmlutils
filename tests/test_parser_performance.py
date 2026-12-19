"""Regression tests for package dispatch and formula reuse on round trips."""

from copy import copy, deepcopy
from pathlib import Path
from typing import Any

import libsbml
import pytest

from sbmlutils.factory import Document, Package, create_model
from sbmlutils.native import use_python, use_rust
from sbmlutils.parser import sbml_to_model
from sbmlutils.validation import ConstructionError

CORE = "http://www.sbml.org/sbml/level3/version2/core"
SOURCE = f"""<sbml xmlns="{CORE}" level="3" version="2">
<model id="m"><listOfParameters>
<parameter id="x" constant="false"/><parameter id="y" constant="true" value="2"/>
</listOfParameters><listOfRules><assignmentRule variable="x">
<math xmlns="http://www.w3.org/1998/Math/MathML">
<apply><plus/><ci>y</ci><cn type="integer">3</cn></apply>
</math></assignmentRule></listOfRules></model></sbml>"""


def test_core_skips_package_probes(monkeypatch: pytest.MonkeyPatch) -> None:
    """Only the document needs to be queried for absent packages."""
    original = libsbml.SBase.getPlugin

    def get_plugin(element: libsbml.SBase, key: str | int) -> Any:
        if not isinstance(element, libsbml.SBMLDocument):
            pytest.fail(f"Unexpected {key} probe on {element.getElementName()}")
        return original(element, key)

    monkeypatch.setattr(libsbml.SBase, "getPlugin", get_plugin)
    assert len(sbml_to_model(SOURCE).parameters) == 2


def test_package_dispatch_uses_namespace() -> None:
    """Nonstandard prefixes still enable parsing of FBC data."""
    xml = f"""<sbml xmlns="{CORE}" level="3" version="2"
        xmlns:other="http://www.sbml.org/sbml/level3/version1/fbc/version2"
        other:required="false"><model id="m" other:strict="false"/></sbml>"""
    parsed = sbml_to_model(xml)
    assert parsed.packages == [Package.FBC_V2]
    assert parsed.strict is False
    assert not sbml_to_model(SOURCE).packages


def test_reuse_only_unchanged_math(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Unchanged formulas survive copying and repeated writes, edits reparse."""
    original = libsbml.parseL3FormulaWithModel
    parsed: list[str] = []

    def parse(text: str, model: libsbml.Model) -> libsbml.ASTNode:
        parsed.append(text)
        return original(text, model)

    monkeypatch.setattr(libsbml, "parseL3FormulaWithModel", parse)
    model = deepcopy(sbml_to_model(SOURCE))
    assert model.rules[0].value == "y + 3"
    model.rules[0].value = copy(model.rules[0].value)
    for _ in range(2):
        doc = Document(model).create_sbml()
        assert doc.getModel().getRule(0).getMath().getChild(1).getInteger() == 3
    assert not parsed

    model.rules[0].value = "y * 4"
    path = tmp_path / "edited.xml"
    with use_rust() as session:
        create_model(model, path, strict=True, validate=False)
    assert session.writes == 1
    assert not parsed
    native = libsbml.readSBMLFromFile(str(path))
    assert native.getModel().getRule(0).getMath().getType() == libsbml.AST_TIMES
    with use_python():
        create_model(model, path, strict=True, validate=False)
    assert parsed == ["y * 4"]
    reloaded = libsbml.readSBMLFromFile(str(path))
    assert reloaded.getModel().getRule(0).getMath().getType() == libsbml.AST_TIMES


def test_invalid_formula_edit_preserves_destination(tmp_path: Path) -> None:
    """Invalid replacement text cannot fall back to the original syntax tree."""
    model = sbml_to_model(SOURCE)
    path = tmp_path / "existing.xml"
    path.write_text(SOURCE)
    model.rules[0].value = "y * ("
    with pytest.raises(ConstructionError) as error:
        create_model(model, path, strict=True, validate=False)
    assert any(d.code == "math_parse_failed" for d in error.value.diagnostics)
    assert path.read_text() == SOURCE
