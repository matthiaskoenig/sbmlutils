"""Verify document reuse through the public Python API."""

import json
from pathlib import Path
from unittest.mock import patch

import pytest
from test_roundtrip import SEMANTIC_DIR, requires_testsuite

from sbmlutils.factory import Model, Parameter, create_model
from sbmlutils.io import files
from sbmlutils.native import (
    _core,
    build_document,
    open_document,
    use_python,
    use_rust,
    validate_sbml_rust,
)
from sbmlutils.parser import sbml_to_model
from sbmlutils.validation import SBMLValidationError, ValidationOptions

core = _core()
pytestmark = pytest.mark.skipif(
    not hasattr(core, "Document"), reason="requires the shared Rust document API"
)


@pytest.mark.parametrize("newline", ["\n", "\r\n"], ids=["lf", "crlf"])
def test_snapshot_is_immutable_and_reusable(tmp_path: Path, newline: str) -> None:
    """The snapshot outlives its input and has no mutable Python state."""
    path = tmp_path / "source.xml"
    xml = build_document(
        {"id": "m", "parameters": [{"id": "k", "value": 2, "units": "second"}]}
    ).replace("\n", newline)
    path.write_bytes(xml.encode("utf-8"))
    doc = open_document(path)
    path.unlink()
    assert doc.validate() == doc.validate(options={}) == validate_sbml_rust(xml)
    assert doc.validate(options={"specification": False}) == validate_sbml_rust(
        xml, validation_options=ValidationOptions(specification_checks=False)
    )
    doc.decode()["parameters"].clear()
    with pytest.raises(ValueError, match="missing"):
        doc.edit([{"op": "set_parameter", "id": "missing", "value": 5}])
    edited = doc.edit([{"op": "set_parameter", "id": "k", "value": 4}])
    assert edited.decode()["parameters"][0]["value"] == 4
    assert doc.xml == xml
    with (
        patch.object(core, "decode_factory", side_effect=AssertionError),
        patch.object(core, "validate", side_effect=AssertionError),
        use_rust(allow_fallback=False) as session,
    ):
        model = sbml_to_model(doc, validate=True)
        assert session.reads == 1
        model.parameters[0].value = 8
        assert doc.decode()["parameters"][0]["value"] == 2
        assert sbml_to_model(xml, validate=True).sid == "m"
    with use_python():
        assert sbml_to_model(edited).parameters[0].value == 4


@pytest.mark.parametrize("suffix", [".xml", ".xml.gz", ".xml.bz2", ".zip"])
def test_validate_written_snapshot(tmp_path: Path, suffix: str) -> None:
    """All output formats can reuse the checked tree after reading the file."""
    path = tmp_path / f"model{suffix}"
    with (
        patch.object(core, "validate", side_effect=AssertionError),
        patch.object(core, "build", side_effect=AssertionError),
        use_rust(allow_fallback=False),
    ):
        assert build_document({"id": "m"})
        result = create_model(Model("m"), path, atomic=True)
        assert result.validation is not None
        assert result.validation.backend == "rust"
    assert open_document(path).decode()["id"] == "m"


def test_validate_changed_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The saved file takes precedence over a previously validated tree."""
    path = tmp_path / "saved.xml"
    path.write_text("original", encoding="utf-8")
    write = files.write_text

    def change_output(output: Path, text: str) -> None:
        assert 'id="k"' in text
        write(output, text.replace('id="k"', 'id="bad id"'))

    monkeypatch.setattr(files, "write_text", change_output)
    model = Model("m", parameters=[Parameter("k", 2, unit="second")])
    with use_rust(allow_fallback=False), pytest.raises(SBMLValidationError):
        create_model(model, path, atomic=True)
    assert path.read_text(encoding="utf-8") == "original"


def test_typed_input_limits() -> None:
    """Invalid recursive or nonfinite Python values must fail before building."""
    recursive: dict[str, object] = {"id": "m"}
    recursive["parameters"] = [recursive]
    with pytest.raises(ValueError, match="nesting"):
        build_document(recursive)
    with pytest.raises(ValueError, match="nonfinite"):
        build_document({"id": "m", "parameters": [{"id": "k", "value": float("inf")}]})


@pytest.mark.sbml_testsuite
@requires_testsuite
def test_snapshot_matches_portable_contract() -> None:
    """Check all Level 3 projections and compare output with the JSON builder."""
    paths = sorted(SEMANTIC_DIR.glob("*/*-sbml-l3v[12].xml"))
    assert paths
    for path in paths:
        doc = open_document(path)
        definition = doc.decode()
        assert definition == core.decode_document(doc.xml), path
        assert doc.validate() == validate_sbml_rust(doc.xml), path
        request = {"contract": "sbmlutils/1", "op": "build", "model": definition}
        response = json.loads(core.run(json.dumps(request).encode()))
        assert response["ok"], path
        assert core.Document.from_model(definition).xml == response["result"], path
