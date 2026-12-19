"""Strict construction must finish before either writer opens the destination."""

from pathlib import Path
from typing import Any, Literal

import libsbml
import pytest

from sbmlutils.factory import (
    AssignmentRule,
    Compartment,
    Document,
    InitialAssignment,
    KineticLaw,
    LocalParameter,
    Model,
    ModelUnits,
    Parameter,
    Reaction,
    Species,
    Unit,
    UnitDefinition,
    create_model,
)
from sbmlutils.metadata import BQB
from sbmlutils.native import use_python, use_rust
from sbmlutils.validation import ConstructionError, record_construction_diagnostic


@pytest.mark.parametrize("version", [1, 2])
def test_strict_core_uses_native_writer(tmp_path: Path, version: int) -> None:
    """Compare global and local symbols and formulas with the mutable factory."""
    model = Model(
        "decay",
        units=[UnitDefinition("per_second", units=[Unit("second", exponent=-1)])],
        model_units=ModelUnits(
            time="second", extent="mole", substance="mole", volume="litre"
        ),
        compartments=[Compartment("c", 1, "litre", spatialDimensions=3)],
        species=[Species("A", "c", initialAmount=1, hasOnlySubstanceUnits=True)],
        parameters=[Parameter("p", None, constant=False), Parameter("q", None)],
        assignments=[InitialAssignment("q", "2")],
        rules=[AssignmentRule("p", "q + 1")],
        reactions=[
            Reaction(
                "loss",
                equation="A ->",
                formula=KineticLaw(
                    "k * A", local_parameters=[LocalParameter("k", 2, "per_second")]
                ),
            )
        ],
    )
    path = tmp_path / "decay.xml"
    with use_rust() as session:
        result = create_model(
            model, path, sbml_version=version, strict=True, validate=False
        )
    assert (session.writes, session.fallbacks) == (1, [])
    assert result.diagnostics == ()
    with use_python():
        reference = create_model(
            model,
            tmp_path / "reference.xml",
            sbml_version=version,
            strict=True,
            validate=False,
        )
    for source in (path, reference.sbml_path):
        doc = libsbml.readSBMLFromFile(str(source))
        assert not doc.getNumErrors(libsbml.LIBSBML_SEV_ERROR)
        built = doc.getModel()
        assert built.getId() == "decay"
        assert not built.getParameter("p").getConstant()
        assert built.getInitialAssignment(0).getSymbol() == "q"
        assert built.getRule(0).getVariable() == "p"
        assert libsbml.formulaToL3String(built.getRule(0).getMath()) == "q + 1"
        law = built.getReaction("loss").getKineticLaw()
        assert law.getLocalParameter("k").getUnits() == "per_second"
        assert libsbml.formulaToL3String(law.getMath()) == "k * A"


@pytest.mark.parametrize(
    ("model", "code"),
    [
        (
            Model("m", parameters=[Parameter("invalid id", 1)]),
            "libsbml_operation_failed",
        ),
        (
            Model("m", parameters=[Parameter("p", 1, sboTerm="SBO:01")]),
            "libsbml_operation_failed",
        ),
        (Model("m", rules=[AssignmentRule("missing", "1")]), "implicit_parameter"),
        (
            Model(
                "m",
                parameters=[Parameter("p", None, constant=False)],
                rules=[AssignmentRule("p", "2", name="unsupported")],
            ),
            "unsupported_attribute",
        ),
        (
            Model("m", reactions=[Reaction("r", "=> A", formula="p * (")]),
            "math_parse_failed",
        ),
    ],
    ids=["identifier", "sbo-spelling", "undeclared", "name-v1", "math"],
)
def test_strict_loss_falls_back_before_writing(
    tmp_path: Path, model: Model, code: str
) -> None:
    """Recover the detailed reference diagnostic without touching an existing file."""
    path = tmp_path / "protected.xml"
    path.write_text("unchanged", encoding="utf-8")
    with use_rust() as session, pytest.raises(ConstructionError) as caught:
        create_model(
            model,
            path,
            strict=True,
            sbml_version=1,
            validate=False,
            create_antimony=True,
        )
    assert session.writes == 0
    assert len(session.fallbacks) == 1
    assert code in [d.code for d in caught.value.diagnostics]
    assert path.read_text(encoding="utf-8") == "unchanged"
    assert not path.with_suffix(".ant").exists()


@pytest.mark.parametrize("severity", ["warning", "error", "info"])
def test_diagnostics_checked_after_encoding_before_file_creation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    severity: Literal["warning", "error", "info"],
) -> None:
    """A late finding must have the same effect as a failed libSBML setter."""
    path = tmp_path / "missing" / "strict.xml"
    with use_rust() as session:
        build = session.core.build

        def build_with_finding(data: dict[str, Any]) -> str:
            xml: str = build(data)
            record_construction_diagnostic("late", "during encoding", severity=severity)
            return xml

        monkeypatch.setattr(session.core, "build", build_with_finding)
        if severity == "info":
            result = create_model(Model("m"), path, strict=True, validate=False)
            assert result.diagnostics[0].code == "late"
            assert session.writes == 1
            assert path.exists()
        else:
            with pytest.raises(ConstructionError) as caught:
                create_model(Model("m"), path, strict=True, validate=False)
            assert caught.value.diagnostics[0].code == "late"
            assert not path.parent.exists()
            assert session.writes == 0
        assert session.fallbacks == []


def test_strict_annotations_keep_reference_diagnostics(tmp_path: Path) -> None:
    """Retained noncanonical annotation resources remain informational."""
    resource = "urn:miriam::bar"
    model = Model("m", parameters=[Parameter("p", 1, annotations=[(BQB.IS, resource)])])
    with use_rust() as session:
        result = create_model(model, tmp_path / "p.xml", strict=True, validate=False)
    assert session.writes == 1
    assert not session.fallbacks
    assert any(
        d.code == "annotation_resource_fallback" and d.severity == "info"
        for d in result.diagnostics
    )
    doc = libsbml.readSBMLFromFile(str(result.sbml_path))
    assert doc.getModel().getParameter("p").getCVTerm(0).getResourceURI(0) == resource


def test_document_retains_mutable_libsbml_identity() -> None:
    """Explicit Document construction exposes the same mutable libSBML tree."""
    definition = Document(Model("m", parameters=[Parameter("x", 1)]))
    with use_rust() as session:
        doc = definition.create_sbml()
        assert doc is definition.doc
        status = doc.getModel().getParameter("x").setValue(17)
        assert status == libsbml.LIBSBML_OPERATION_SUCCESS
        reloaded = libsbml.readSBMLFromString(definition.get_sbml())
    assert reloaded.getModel().getParameter("x").getValue() == 17
    assert session.writes == 0
