"""Public document functions share source kinds and preserve earlier names."""

from pathlib import Path
from types import MappingProxyType
from unittest.mock import patch

import pytest
from test_native_flatten import INTERNAL, _external

from sbmlutils import native
from sbmlutils.io import files, read_sbml, read_sbml_checked, validate_sbml
from sbmlutils.validation import ValidationOptions

core = native._core()


def test_public_document_names() -> None:
    """The original imports use exactly the same implementation."""
    assert native.validate_sbml_rust is native.validate_document
    assert native.edit_sbml is native.edit_document
    assert native.inspect_sbml is native.inspect_document
    assert all(hasattr(native, name) for name in native.__all__)


def test_document_sources(tmp_path: Path) -> None:
    """File names, paths and XML have the same behavior on older wheels too."""
    definition = MappingProxyType({"id": "m", "parameters": [{"id": "k", "value": 2}]})
    xml = native.build_document(definition, validate=False)
    path = tmp_path / "input.xml.gz"
    files.write_text(path, xml)
    edits = [{"op": "set_parameter", "id": "k", "value": 3}]
    for source in (xml, path, str(path)):
        assert native.inspect_document(source, summary=True)["parameters"] == 1
        assert native.decode_document(source)["id"] == "m"
        assert native.validate_document(source) == native.validate_document(xml)
        edited = native.edit_document(source, edits, validate=False)
        assert native.decode_document(edited)["parameters"][0]["value"] == 3
    assert files.read_text(path) == xml


def test_level_two_snapshot() -> None:
    """The shared bindings expose the original XML and Level 2 model fields."""
    xml = (
        '<sbml xmlns="http://www.sbml.org/sbml/level2/version4" level="2" version="4">'
        '<model id="m"><listOfParameters><parameter id="k" value="2.000"/>'
        "</listOfParameters></model></sbml>"
    )
    with patch.dict("sys.modules", {"sbmlutils_core": None}):
        doc = native.open_document(xml)
        assert doc.xml == xml
        assert native.inspect_document(doc)["parameters"][0]["value"] == 2


@pytest.mark.skipif(not hasattr(core, "Document"), reason="requires snapshot support")
def test_snapshot_interoperability() -> None:
    """Validation and decoding reuse the tree even through the high-level API."""
    xml = native.build_document(
        {"id": "m", "parameters": [{"id": "k", "value": 2, "units": "second"}]}
    )
    doc = native.open_document(xml)
    assert native.open_document(doc) is doc
    assert native.inspect_document(doc) == native.inspect_document(xml)
    assert read_sbml(doc).getModel().getId() == "m"
    loaded, checked = read_sbml_checked(doc)
    assert loaded.getModel().getId() == "m"
    assert checked.is_valid()
    assert validate_sbml(doc, ValidationOptions.reference()).backend == "libsbml"
    with pytest.raises(files.InputSizeLimitError):
        validate_sbml(doc, max_bytes=1)
    with (
        patch.object(core, "validate", side_effect=AssertionError),
        patch.object(core, "decode_document", side_effect=AssertionError),
        patch.object(core, "edit", side_effect=AssertionError),
        native.use_rust(allow_fallback=False),
    ):
        assert native.decode_document(doc) == doc.decode()
        assert native.validate_document(doc) == doc.validate()
        assert validate_sbml(doc).backend == "rust"
        updated = native.edit_document(
            doc, [{"op": "set_parameter", "id": "k", "value": 3}]
        )
        assert native.open_document(updated).decode()["parameters"][0]["value"] == 3
    assert doc.xml == xml
    merged = native.merge_documents([doc, {"id": "merged"}], validate=False)
    assert native.decode_document(merged)["parameters"][0]["id"] == "k"


@pytest.mark.skipif(not hasattr(core, "flatten"), reason="requires bounded flattening")
def test_explicit_comp_sources(tmp_path: Path) -> None:
    """Resolution is explicit, including when a referenced file exists."""
    path = tmp_path / "parent.xml"
    child = tmp_path / "child.xml.gz"
    parent = _external(child.name)
    files.write_text(child, INTERNAL)
    files.write_text(path, parent)
    with pytest.raises(ValueError, match="source not supplied"):
        native.flatten_document(path)
    sources = {child.name: child}
    expected = native.flatten_sbml_rust(parent, sources={child.name: INTERNAL})
    assert native.flatten_document(path, sources=sources) == expected
    report = native.validate_document(path, sources=sources)
    assert report["hierarchy"]["status"] == "flattened"
    if hasattr(core, "Document"):
        doc = native.open_document(path)
        snapshots = {child.name: native.open_document(child)}
        assert native.flatten_document(doc, sources=snapshots) == expected
        assert native.validate_document(doc, sources=snapshots) == report
