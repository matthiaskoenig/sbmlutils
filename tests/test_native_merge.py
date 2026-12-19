"""Merge plain native Core definitions without rebuilding factory objects."""

from copy import deepcopy
from pathlib import Path
from types import MappingProxyType
from typing import Any
from unittest.mock import patch

import libsbml
import pytest

from sbmlutils.io import files
from sbmlutils.native import _core, build_document, decode_document, merge_documents
from sbmlutils.validation import SBMLValidationError, ValidationOptions


def test_merge_documents_in_order(tmp_path: Path) -> None:
    """Mix XML, compressed files and immutable mappings without mutating sources."""
    first = build_document(
        {
            "id": "first",
            "parameters": [{"id": "p", "value": 2, "units": "duration"}],
            "units": [{"id": "duration", "expression": "s"}],
        }
    )
    second = build_document(
        {
            "id": "second",
            "parameters": [{"id": "q", "value": 3, "units": "length"}],
            "units": [{"id": "length", "expression": "m"}],
        }
    )
    path = tmp_path / "second.xml.gz"
    files.write_text(path, second)
    last: dict[str, Any] = {
        "id": "merged",
        "name": "Final name",
        "units": [{"id": "duration", "expression": "min"}],
    }
    snapshot = deepcopy(last)
    core = _core()
    with patch.object(core, "merge", wraps=core.merge) as merge:
        xml = merge_documents(iter((first, path, MappingProxyType(last))))
    merge.assert_called_once()
    assert last == snapshot
    assert files.read_text(path) == second
    doc = libsbml.readSBMLFromString(xml)
    model = doc.getModel()
    assert model.getId() == "merged"
    assert model.getName() == "Final name"
    assert [p.getId() for p in model.getListOfParameters()] == ["p", "q"]
    assert [u.getId() for u in model.getListOfUnitDefinitions()] == [
        "duration",
        "length",
    ]
    assert model.getUnitDefinition("duration").getUnit(0).getMultiplier() == 60


def test_only_validate_combined_document() -> None:
    """Cross-definition references resolve after merging."""
    model = {"id": "a", "parameters": [{"id": "x", "value": 1, "units": "duration"}]}
    unit = {"id": "b", "units": [{"id": "duration", "expression": "s"}]}
    xml = merge_documents(
        [model, unit], validation_options=ValidationOptions(backend="libsbml")
    )
    assert decode_document(xml)["parameters"][0]["units"] == "duration"
    with pytest.raises(SBMLValidationError, match="Merged SBML"):
        merge_documents([model, model, unit])
    unchecked = merge_documents([model, model, unit], validate=False)
    doc = libsbml.readSBMLFromString(unchecked)
    assert doc.getModel().getNumParameters() == 2


@pytest.mark.parametrize(
    ("other", "message"),
    [
        ({"version": 1}, "different SBML versions"),
        ({"level3_formulas": True}, "different formula grammars"),
        ({"packages": {"fbc": 2}}, "plain Core definitions"),
    ],
)
def test_incompatible_definitions(other: dict[str, Any], message: str) -> None:
    """Disabling validation does not bypass the native merger's contract."""
    with pytest.raises(ValueError, match=message):
        merge_documents([{"id": "one"}, {"id": "two", **other}], validate=False)


def test_merge_rejects_lossy_inputs() -> None:
    """Unsupported XML content must not silently disappear."""
    xml = build_document(
        {
            "id": "first",
            "extensions": {
                "notes": '<notes><body xmlns="http://www.w3.org/1999/xhtml"><p>hello</p></body></notes>'
            },
        }
    )
    with pytest.raises(ValueError, match="unsupported"):
        merge_documents([xml, {"id": "second"}])
    with pytest.raises(ValueError, match="at least one"):
        merge_documents([])
    with pytest.raises(TypeError, match="iterable"):
        merge_documents(xml)
