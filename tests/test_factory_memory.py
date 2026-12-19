"""Regression tests for memory use during model creation."""

import weakref
from pathlib import Path

import libsbml
import pytest

from sbmlutils.factory import Model, Parameter, create_model
from sbmlutils.factory import model as factory
from sbmlutils.io import read_sbml, sbml
from sbmlutils.native import use_python
from sbmlutils.validation import ValidationOptions, ValidationResult


def test_release_document_before_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The constructed document should be gone when the file is validated."""
    written: list[weakref.ReferenceType[libsbml.SBMLDocument]] = []
    validate = sbml.validate_sbml
    path = tmp_path / "model.xml"

    def write(doc: libsbml.SBMLDocument, filepath: Path) -> None:
        written.append(weakref.ref(doc))
        sbml.write_sbml(doc, filepath)

    def check(
        source: Path, validation_options: ValidationOptions | None
    ) -> ValidationResult:
        assert source == path
        assert written[0]() is None
        return validate(source, validation_options=validation_options)

    monkeypatch.setattr(factory, "write_sbml", write)
    monkeypatch.setattr(sbml, "validate_sbml", check)
    # Only the reference writer constructs a libSBML tree.
    with use_python():
        result = create_model(
            Model("example"), path, validate=False, raise_on_error=True
        )
    assert result.validation is not None
    assert result.validation.is_valid()


def test_skip_unused_symbol_index(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Models without rules or initial assignments need no symbol index."""

    def unexpected_index(model: libsbml.Model) -> None:
        pytest.fail(f"Unnecessary index for {model.getId()}")

    monkeypatch.setattr(factory._ModelSymbols, "indexed", unexpected_index)
    model = Model("example", parameters=[Parameter("p", value=1)])
    result = create_model(model, tmp_path / "example.xml", strict=True)
    doc = read_sbml(result.sbml_path)
    assert doc.getModel().getParameter("p").getValue() == 1
