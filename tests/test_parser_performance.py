"""Regression tests for package dispatch and formula reuse on round trips."""

import pickle
from copy import copy, deepcopy
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any, ClassVar

import libsbml
import pytest

from sbmlutils.factory import (
    Document,
    KeyValuePair,
    Package,
    Parameter,
    SpeciesReference,
    create_model,
)
from sbmlutils.metadata import BQB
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


@pytest.mark.parametrize("rust", [False, True])
def test_sparse_metadata_roundtrip(tmp_path: Path, rust: bool) -> None:
    """Plain reads and writes leave lists lazy, edits survive the next write."""
    source = f"""<sbml xmlns="{CORE}" level="3" version="2">
    <model id="m"><listOfCompartments><compartment id="c" constant="true"/>
    </listOfCompartments><listOfSpecies>
    <species id="s" compartment="c" constant="false" boundaryCondition="false"
        hasOnlySubstanceUnits="false"/></listOfSpecies><listOfReactions>
    <reaction id="r" reversible="false"><listOfReactants>
    <speciesReference species="s" constant="true" metaid="ref"/>
    </listOfReactants></reaction></listOfReactions></model></sbml>"""
    path = tmp_path / "sparse.xml"
    with use_rust(allow_fallback=False) if rust else use_python():
        model = sbml_to_model(source)
        species = model.species[0]
        ref = model.reactions[0].equation.reactants[0]
        create_model(model, path, sbml_version=2, validate=False)
        if rust:
            create_model(model, path, strict=True, sbml_version=2, validate=False)
        for obj in (species, ref):
            assert {"annotations", "keyValuePairs", "uncertainties"}.isdisjoint(
                vars(obj)
            )
            other = deepcopy(obj)
            for name in ("annotations", "keyValuePairs"):
                items = getattr(obj, name)
                assert items == []
                assert items is getattr(obj, name)
                assert items is not getattr(other, name)
        assert species.uncertainties == []
        assert ref.annotations is not None
        ref.annotations.append((BQB.IS, "https://identifiers.org/chebi:CHEBI:15377"))
        create_model(model, path, sbml_version=2, validate=False)
        saved = sbml_to_model(path).reactions[0].equation.reactants[0]
        assert saved.annotations == ref.annotations


def test_authored_metadata_defaults() -> None:
    """Handwritten definitions keep optional fields and caller-supplied lists."""
    element = Parameter("p", 1)
    ref = SpeciesReference("s")
    assert element.keyValuePairs is element.uncertainties is None
    assert ref.annotations is ref.keyValuePairs is None
    assert element.annotations == []
    pairs: list[KeyValuePair] = []
    explicit = Parameter("q", 2, keyValuePairs=pairs)
    assert explicit.keyValuePairs is pairs
    assert SpeciesReference("s", keyValuePairs=pairs).keyValuePairs is pairs
    explicit.annotations = element.annotations
    assert explicit.annotations is element.annotations


def test_sparse_metadata_copies() -> None:
    """Copies preserve list sharing only for shallow copies."""
    element = sbml_to_model(SOURCE).parameters[0]
    restored = pickle.loads(pickle.dumps(element))  # noqa: S301 - local round trip
    shallow = copy(element)
    assert shallow.annotations is element.annotations
    assert shallow.keyValuePairs is element.keyValuePairs
    assert shallow.uncertainties is element.uncertainties
    assert restored.uncertainties == []
    assert restored.uncertainties is not element.uncertainties
    ref = SpeciesReference("s")
    assert replace(ref) == ref
    assert asdict(ref)["annotations"] is None


def test_metadata_subclass_copy() -> None:
    """Computed fields remain visible and shallow copies retain slotted data."""

    class NamedParameter(Parameter):
        __slots__ = ("label",)
        fields: ClassVar[list[str]] = [*Parameter.fields, "description"]

        @property
        def description(self) -> str:
            return self.label.upper()

    element = NamedParameter("p", 1)
    element.label = "custom"
    assert str(element) == "NamedParameter(p, CUSTOM)"
    assert str(copy(element)) == str(element)
