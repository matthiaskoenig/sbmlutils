"""Integration with the shared Rust backend using the public Python API."""

from pathlib import Path
from typing import Any

import libsbml
import pytest

from sbmlutils.factory import (
    AssignmentRule,
    Compartment,
    Function,
    Model,
    ModelUnits,
    Parameter,
    Reaction,
    Species,
    Unit,
    UnitDefinition,
    create_model,
)
from sbmlutils.io import files, read_sbml
from sbmlutils.native import _core, edit_sbml, inspect_sbml, use_python, use_rust
from sbmlutils.parser import sbml_to_model
from sbmlutils.resources import FBC_ECOLI_CORE_SBML
from sbmlutils.validation import (
    ConstructionError,
    PreservationError,
    SBMLValidationError,
)

core = _core()

SOURCE = """<sbml xmlns="http://www.sbml.org/sbml/level3/version2/core" level="3" version="2">
<model id="m" timeUnits="second"><listOfParameters>
<parameter id="k" value="2" units="dimensionless" constant="true"/>
<parameter id="y" units="dimensionless" constant="false"/>
</listOfParameters><listOfRules><assignmentRule variable="y">
<math xmlns="http://www.w3.org/1998/Math/MathML"><apply><times/><ci>k</ci><ci>k</ci></apply></math>
</assignmentRule></listOfRules></model></sbml>"""


@pytest.mark.parametrize("suffix", [".xml", ".xml.gz", ".xml.bz2", ".zip"])
def test_high_level_roundtrip(tmp_path: Path, suffix: str) -> None:
    """A parsed, modified model still gets final serialized libSBML validation."""
    path = tmp_path / ("rust" + suffix)
    source = tmp_path / ("source" + suffix)
    files.write_text(source, SOURCE)
    with use_rust() as session:
        model = sbml_to_model(source, strict_preservation=True)
        assert isinstance(model, Model)
        assert model.parsed
        assert model.rules[0].value == "k * k"
        model.parameters[0].value = 4.5
        model.rules[0].value = "k + k"
        result = create_model(model, path, sbml_version=2, raise_on_error=True)
        assert result.model is model
        assert result.validation is not None
        assert result.validation.is_valid()
    assert session.reads == session.writes == 1
    assert not session.fallbacks
    doc = read_sbml(path)
    assert doc.isSetNotes()
    assert doc.getModel().getParameter("k").getValue() == 4.5
    assert doc.getModel().getRule(0).getMath().getType() == libsbml.AST_PLUS


def test_authored_reaction(tmp_path: Path) -> None:
    """The original authoring API supports model units and kinetic math."""
    model = Model(
        sid="decay",
        units=[UnitDefinition("per_second", units=[Unit("second", exponent=-1)])],
        model_units=ModelUnits(
            time="second", extent="mole", substance="mole", volume="litre"
        ),
        compartments=[Compartment("cell", 1, "litre", spatialDimensions=3)],
        species=[
            Species(
                "A",
                "cell",
                initialAmount=1,
                substanceUnit="mole",
                hasOnlySubstanceUnits=True,
            )
        ],
        parameters=[Parameter("k", 1.25, "per_second")],
        reactions=[Reaction("loss", equation="A ->", formula="k * A")],
    )
    path = tmp_path / "decay.xml"
    with use_rust() as session:
        create_model(model, path, raise_on_error=True)
    assert session.writes == 1
    doc = read_sbml(path)
    assert doc.getModel().getNumUnitDefinitions() == 1
    assert doc.getModel().getReaction(0).getReactant(0).getSpecies() == "A"


def test_scope_and_strict_fallback(tmp_path: Path) -> None:
    """Fallback keeps grouping, strict errors and protection of an existing file."""
    path = tmp_path / "keep.xml"
    path.write_text(SOURCE)
    with use_rust() as outer:
        with use_rust() as inner:
            with pytest.raises(PreservationError):
                sbml_to_model(
                    SOURCE.replace(
                        '<model id="m" timeUnits="second">',
                        '<notes><body xmlns="http://www.w3.org/1999/xhtml"><p>keep</p></body></notes><model id="m" timeUnits="second">',
                    ),
                    strict_preservation=True,
                )
            assert len(inner.fallbacks) == 1
        parsed = sbml_to_model(SOURCE)
        parsed.rules[0].value = "k * ("
        with pytest.raises(ConstructionError):
            create_model(parsed, path, strict=True)
    assert outer.reads == 1
    assert outer.writes == 0
    assert len(outer.fallbacks) == 1
    assert path.read_text() == SOURCE
    sbml_to_model(SOURCE)
    assert outer.reads == 1


def test_implicit_target_in_rust_writer(tmp_path: Path) -> None:
    """A rule creating a parameter uses the original factory semantics."""
    model = Model("implicit", rules=[AssignmentRule(variable="p", value="3")])
    path = tmp_path / "implicit.xml"
    with use_rust() as session:
        result = create_model(model, path, validate=False)
    assert session.writes == 1
    assert not session.fallbacks
    assert any(d.code == "implicit_parameter" for d in result.diagnostics)
    doc = read_sbml(path)
    assert not doc.getModel().getParameter("p").getConstant()


@pytest.mark.parametrize("newline", ["\n", "\r\n"], ids=["lf", "crlf"])
def test_direct_batch_edits_and_validation(tmp_path: Path, newline: str) -> None:
    """Only intended bytes change, and invalid units cause a validation error."""
    path = tmp_path / "source.xml"
    source = SOURCE.replace("\n", newline).encode()
    path.write_bytes(source)
    updated = edit_sbml(path, [{"op": "set_parameter", "id": "k", "value": 2.5}])
    assert updated.encode() == source.replace(b'value="2"', b'value="2.5"')
    assert inspect_sbml(updated, summary=True)["parameters"] == 2
    assert inspect_sbml(updated)["parameters"][0]["value"] == 2.5
    with pytest.raises(SBMLValidationError):
        edit_sbml(path, [{"op": "set_units", "id": "k", "units": "missing"}])
    assert path.read_bytes() == source


def test_expression_metadata(tmp_path: Path) -> None:
    """Preserve Level 3 Version 2 metadata, including on an anonymous event."""
    source = core.build(
        {
            "id": "test",
            "parameters": [{"id": "k", "constant": False, "value": 2}],
            "events": [
                {
                    "trigger": "gt(k,1)",
                    "trigger_metadata": {"meta_id": "trigger.1"},
                    "delay": "3",
                    "delay_metadata": {"id": "wait"},
                    "priority": "4",
                    "priority_metadata": {"name": "high"},
                    "assignments": [{"variable": "k", "math": "0", "meta_id": "a-1"}],
                }
            ],
        }
    )
    path = tmp_path / "event.xml"
    with use_rust() as session:
        model = sbml_to_model(source, strict_preservation=True)
        assert model.parameters[0].uncertainties == []
        assert model.events[0].sid is None
        create_model(model, path, sbml_version=2, validate=False)
    assert session.reads == session.writes == 1
    doc = read_sbml(path)
    event = doc.getModel().getEvent(0)
    assert event.getTrigger().getMetaId() == "trigger.1"
    assert event.getDelay().getIdAttribute() == "wait"
    assert event.getPriority().getName() == "high"
    assert event.getEventAssignment(0).getMetaId() == "a-1"


def test_package_metadata_roundtrip(tmp_path: Path) -> None:
    """The normal parser and writer retain the FBC objectives and genes."""
    output = tmp_path / "ecoli.xml"
    with use_rust() as session:
        model = sbml_to_model(FBC_ECOLI_CORE_SBML)
        create_model(model, output, validate=False)
    # The source contains an empty RDF bag. Preserve it as opaque XML.
    assert session.reads == int(hasattr(session.core, "decode_annotation"))
    assert session.writes == int(hasattr(session.core, "annotation_terms"))
    assert len(session.fallbacks) == 2 - session.reads - session.writes
    doc = read_sbml(output)
    fbc = doc.getModel().getPlugin("fbc")
    assert fbc.getNumObjectives() == len(model.objectives) == 1
    assert fbc.getNumGeneProducts() == len(model.gene_products) == 137
    assert sum(g.getNumCVTerms() for g in fbc.getListOfGeneProducts()) == 136


def test_explicit_function_lambda_roundtrip(tmp_path: Path) -> None:
    """Keep the supplied argument bindings when writing an infix lambda."""
    path = tmp_path / "function.xml"
    model = Model("m", functions=[Function("f", "lambda(x, y, x + y)")])
    with use_rust() as backend:
        create_model(model, path, sbml_level=3, sbml_version=2)
    assert backend.writes == 1
    doc = read_sbml(path)
    function = doc.getModel().getFunctionDefinition("f")
    assert function.getNumArguments() == 2
    assert function.getBody().getType() == libsbml.AST_PLUS


def test_older_standalone_wheel_does_not_hide_document_api(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A pre-0.4 standalone provider shares the contract but lacks snapshots."""
    import sys
    from types import ModuleType

    older = ModuleType("sbmlutils_core")
    monkeypatch.setattr(older, "CONTRACT", core.CONTRACT, raising=False)
    monkeypatch.setattr(older, "decode_document", core.decode_document, raising=False)
    monkeypatch.setitem(sys.modules, "sbmlutils_core", older)
    with use_rust() as backend:
        assert backend.core.__name__ == "sbmlsim_core.sbml"
        assert backend.core.Document(SOURCE).validate()["findings"] == []


def test_integrated_authoring_without_standalone_wheel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The simulation wheel alone supplies every high-level native operation."""
    import sys

    monkeypatch.setitem(sys.modules, "sbmlutils_core", None)
    with use_rust() as backend:
        assert backend.core.__name__ == "sbmlsim_core.sbml"
        edited = edit_sbml(SOURCE, [{"op": "set_parameter", "id": "k", "value": 7}])
        assert inspect_sbml(edited)["parameters"][0]["value"] == 7
        assert sbml_to_model(edited).parameters[0].value == 7
        assert backend.reads == 1


def test_backend_observability_and_required_rust(tmp_path: Path) -> None:
    """Fallback reasons are scoped to one call and strict dispatch is opt-in."""

    class CustomParameter(Parameter):
        pass

    custom = Model("custom", parameters=[CustomParameter("p", 3)])
    path = tmp_path / "out.xml"
    legacy = """<?xml version="1.0" encoding="UTF-8"?>
<sbml xmlns="http://www.sbml.org/sbml/level2/version4" level="2" version="4">
<model id="m"/></sbml>"""
    with use_rust() as session:
        delegated = sbml_to_model(legacy)
        assert delegated.reader_backend == "libsbml"
        assert delegated.reader_fallbacks == tuple(session.fallbacks)
        assert delegated.reader_fallbacks
        first = create_model(custom, path, validate=False)
        assert first.writer_backend == "libsbml"
        assert len(first.writer_fallbacks) == 1
        assert first.writer_fallbacks[0].startswith("write:")
        model = sbml_to_model(SOURCE)
        assert model.reader_backend == "rust"
        assert model.reader_fallbacks == ()
        second = create_model(model, path, validate=False)
        assert second.writer_backend == "rust"
        assert second.writer_fallbacks == ()
    before = path.read_bytes()
    with use_rust(allow_fallback=False):
        with pytest.raises(ValueError, match="fallback disabled: read"):
            sbml_to_model(legacy)
        with pytest.raises(ValueError, match="fallback disabled: write"):
            create_model(custom, path)
    assert path.read_bytes() == before


@pytest.mark.parametrize("suffix", [".xml", ".xml.gz", ".xml.bz2", ".zip"])
def test_atomic_validated_output(tmp_path: Path, suffix: str) -> None:
    """Publish only good SBML, preserve archive names and display decompressed XML."""
    from zipfile import ZipFile

    path = tmp_path / ("published" + suffix)
    path.write_text("keep")
    invalid = Model("bad", parameters=[Parameter("p", 1, unit="unknown_unit")])
    with pytest.raises(SBMLValidationError):
        create_model(invalid, path, validate=False, atomic=True)
    assert path.read_text() == "keep"
    assert list(tmp_path.iterdir()) == [path]
    result = create_model(Model("good"), path, atomic=True, show_sbml=True)
    assert result.validation is not None
    assert result.validation.backend == "rust"
    assert result.sbml_path == path
    assert list(tmp_path.iterdir()) == [path]
    doc = read_sbml(path)
    assert doc.getModel().getId() == "good"
    if suffix == ".zip":
        with ZipFile(path) as archive:
            assert archive.namelist() == ["published.xml"]


def test_select_backend_separately_from_raise(tmp_path: Path) -> None:
    """Callers can request reference findings or enforce the selected screening."""
    with use_rust():
        result = create_model(
            Model("m"), tmp_path / "ref.xml", reference_validation=True
        )
        assert result.validation is not None
        assert result.validation.backend == "libsbml"
        result = create_model(
            Model("m"),
            tmp_path / "rust.xml",
            raise_on_error=True,
            reference_validation=False,
        )
        assert result.validation is not None
        assert result.validation.backend == "rust"
        assert not result.validation.complete


def test_core_writes_do_not_walk_package_graph(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Plain Core encoding discovers extension use during its usual traversal."""

    def unexpected(*_args: object) -> None:
        pytest.fail("A plain model should not require a separate package walk")

    monkeypatch.setattr(Model, "_required_packages", unexpected)
    monkeypatch.setattr("sbmlutils.factory.model._scan", unexpected)
    with use_rust(allow_fallback=False):
        create_model(sbml_to_model(SOURCE), tmp_path / "core.xml", validate=False)


@pytest.mark.skipif(
    not getattr(core, "FACTORY_TRANSFER", False), reason="requires factory transfer"
)
@pytest.mark.parametrize("snapshot", [False, True])
def test_factory_transfer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, snapshot: bool
) -> None:
    """The native projection supplies final objects and the writer consumes rows."""
    from sbmlutils._native import reader, writer
    from sbmlutils.native import open_document

    original = reader._model

    def check_model(data: dict) -> Model:
        assert isinstance(data["parameters"][0], Parameter)
        assert isinstance(data["rules"][0], AssignmentRule)
        model = original(data)
        assert model.parameters[0] is data["parameters"][0]
        return model

    def unexpected(*_args: object, **_kwargs: object) -> None:
        pytest.fail("A plain model should not materialize a writer definition")

    monkeypatch.setattr(reader, "_model", check_model)
    monkeypatch.setattr(writer, "_encode", unexpected)
    path = tmp_path / "direct.xml"
    with use_rust(allow_fallback=False) as session:
        model = sbml_to_model(open_document(SOURCE) if snapshot else SOURCE)
        model.parameters[0].value = 7
        create_model(model, path, sbml_version=2, validate=snapshot)
        assert (session.reads, session.writes) == (1, 1)
    saved = core.decode_document(path.read_bytes())
    assert saved["parameters"][0]["value"] == 7
    assert saved["rules"] == core.decode_document(SOURCE)["rules"]


def test_late_package_owner_restarts_cleanly(tmp_path: Path) -> None:
    """A port discovered after a plain parameter keeps earlier metadata unique."""
    model = Model(
        "m",
        parameters=[
            Parameter("a", 3, metaId="meta_a"),
            Parameter("b", 4, port=True),
        ],
    )
    path = tmp_path / "port.xml"
    with use_rust(allow_fallback=False):
        create_model(model, path, validate=False)
    saved = core.decode_document(path.read_bytes())
    assert [row["id"] for row in saved["parameters"]] == ["a", "b"]
    assert saved["parameters"][0]["meta_id"] == "meta_a"
    assert saved["packages"] == {"comp": 1}
    assert path.read_text().count('comp:idRef="b"') == 1


def _walked_model() -> Model:
    """A comp model with model definitions, ports, uncertainties and RDF."""
    from sbmlutils import factory as f
    from sbmlutils.metadata import BQB

    def parameters(prefix: str) -> list[f.Parameter]:
        return [
            f.Parameter(
                f"{prefix}_k",
                1.0,
                port=True,
                annotations=[(BQB.IS, "sbo/SBO:0000002")],
                uncertainties=[
                    f.Uncertainty(
                        uncertParameters=[
                            f.UncertParameter(type=f.DISTRIB_UNCERTTYPE_MEAN, value=1.0)
                        ]
                    )
                ],
            )
        ]

    return Model(
        "main",
        parameters=parameters("main"),
        model_definitions=[
            f.ModelDefinition(sid, parameters=parameters(sid)) for sid in ("a", "b")
        ],
        submodels=[
            f.Submodel("sub_a", modelRef="a"),
            f.Submodel("sub_b", modelRef="b"),
        ],
    )


@pytest.mark.parametrize("backend", [use_python, use_rust])
def test_document_is_walked_once_per_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, backend: Any
) -> None:
    """The packages and the metaids of a document are read off one walk.

    Every model definition was walked for its packages by the document and
    again on its own, once more for each by the Rust writer, and the whole
    document a further time for its metaids.
    """
    import sbmlutils.factory.model as module

    walks: list[object] = []
    walk = module._iter_sbases_with_model

    def spy(value: object, in_model: bool = True, seen: set[int] | None = None) -> Any:
        if seen is None:
            walks.append(value)
            seen = set()
        return walk(value, in_model, seen)

    monkeypatch.setattr(module, "_iter_sbases_with_model", spy)
    with backend() as session:
        result = create_model(_walked_model(), tmp_path / "comp.xml", validate=False)
    if session is not None:
        assert result.writer_backend == "rust", session.fallbacks
    assert len(walks) == 1, walks
    document = libsbml.readSBMLFromString((tmp_path / "comp.xml").read_text())
    assert document.getNumErrors() == 0
    assert {
        document.getPlugin(k).getPackageName() for k in range(document.getNumPlugins())
    } == {"comp", "distrib"}
    ports = document.getModel().getPlugin("comp").getListOfPorts()
    assert [port.getMetaId() for port in ports] == ["main_k_port"]
