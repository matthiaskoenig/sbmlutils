"""Public validation behavior for XML, files and mutable documents."""

from pathlib import Path
from zipfile import ZipFile

import libsbml
import pytest

from sbmlutils.console import quiet
from sbmlutils.io import (
    files,
    read_sbml,
    read_sbml_checked,
    validate_doc,
    validate_sbml,
    write_sbml,
    write_sbml_checked,
)
from sbmlutils.validation import (
    SBMLValidationError,
    ValidationOptions,
    ValidationResult,
)

_DECL = '<?xml version="1.0" encoding="UTF-8"?>\n'
_XML = (
    _DECL + '<sbml xmlns="http://www.sbml.org/sbml/level3/version2/core" '
    'level="3" version="2">\n<model id="m"/>\n</sbml>'
)
_DUPLICATE = _XML.replace(
    '<model id="m"/>',
    '<model id="m"><listOfParameters>'
    + 2 * '<parameter id="x" constant="true" units="dimensionless" value="1"/>'
    + "</listOfParameters></model>",
)


@pytest.mark.parametrize("suffix", ["", ".xml", ".xml.gz", ".xml.bz2", ".xml.zip"])
def test_nul_cannot_truncate_xml(tmp_path: Path, suffix: str) -> None:
    """An embedded NUL must fail even after a complete document."""
    xml = _XML + "\0trailing data"
    source: str | Path = xml
    if suffix:
        source = tmp_path / f"model{suffix}"
        files.write_text(source, xml)
    for limit in (None, len(xml)):
        with pytest.raises(ValueError, match="E1006"):
            read_sbml(source, max_bytes=limit)
        for options in (None, ValidationOptions.reference()):
            with quiet():
                result = validate_sbml(source, options, max_bytes=limit)
            assert libsbml.BadlyFormedXML in {err.error_id for err in result.errors}
    with pytest.raises(files.InputSizeLimitError):
        validate_sbml(source, max_bytes=len(xml) - 1)


@pytest.mark.parametrize("suffix", [".xml", ".xml.gz", ".xml.bz2", ".zip"])
def test_bounded_file_keeps_declaration_errors_and_locations(
    tmp_path: Path, suffix: str
) -> None:
    """The bounded path should report the original line and preserve the base URI."""
    xml = _XML.removeprefix(_DECL).replace('id="m"', 'id="m" extra="a"')
    path = tmp_path / ("m" + suffix)
    files.write_text(path, xml)
    with quiet():
        expected = validate_sbml(path, ValidationOptions.reference())
        actual = validate_sbml(path, max_bytes=len(xml))
    assert {
        libsbml.BadXMLDecl,
        libsbml.MissingXMLEncoding,
        libsbml.AllowedAttributesOnModel,
    } <= {e.error_id for e in expected.errors}
    assert actual.errors == expected.errors
    doc = read_sbml(path, max_bytes=len(xml))
    assert doc.getLocationURI() == read_sbml(path).getLocationURI()
    assert doc.getModel().getLine() == 2


def test_zip_entry_error_becomes_read_finding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Encrypted ZIP entries use the same error path as corrupt archives."""
    path = tmp_path / "m.zip"
    files.write_text(path, _XML)

    def unsupported(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("encrypted archive")

    monkeypatch.setattr(ZipFile, "open", unsupported)
    with pytest.raises(OSError, match="encrypted archive"):
        files.read_text(path)
    with quiet():
        assert not validate_sbml(path, max_bytes=5000).is_valid()


def test_reference_restores_categories(monkeypatch: pytest.MonkeyPatch) -> None:
    """Caller-supplied flags survive normal and exceptional reference runs."""
    doc = read_sbml(_DUPLICATE)
    doc.setConsistencyChecks(libsbml.LIBSBML_CAT_SBO_CONSISTENCY, False)
    before = doc.getApplicableValidators()
    options = ValidationOptions(
        backend="libsbml", identifier_consistency=False, internal_consistency=False
    )
    with quiet():
        result = validate_doc(doc, validation_options=options)
    assert result.backend == "libsbml"
    assert not result.complete
    assert set(result.skipped_checks) == {"identifier", "internal"}
    assert "units" in result.enabled_checks
    assert "Rust" not in str(result.table().title)
    assert doc.getApplicableValidators() == before
    doc.checkConsistency()
    assert 10301 in {doc.getError(i).getErrorId() for i in range(doc.getNumErrors())}

    def failure(_doc: libsbml.SBMLDocument) -> None:
        raise RuntimeError("failed check")

    monkeypatch.setattr(
        libsbml.SBMLDocument, "checkConsistencyWithStrictUnits", failure
    )
    with pytest.raises(RuntimeError, match="failed check"):
        validate_doc(doc, options)
    assert doc.getApplicableValidators() == before
    assert 10301 in {doc.getError(i).getErrorId() for i in range(doc.getNumErrors())}


def test_mixed_results_retain_original_profiles() -> None:
    """Combining engines should retain findings and all native details."""
    with quiet():
        rust = validate_sbml(_DUPLICATE, ValidationOptions.fast())
        reference = validate_sbml(_XML, ValidationOptions.reference())
    assert rust.backend == "rust"
    assert not rust.complete
    assert rust.rust_report is not None
    assert "units" in rust.skipped_checks
    assert set(rust.rust_report["skipped"]) <= set(rust.skipped_checks)
    assert reference.complete
    assert not reference.skipped_checks
    mixed = ValidationResult.from_results(iter([rust, reference]))
    assert mixed.backend == "mixed"
    assert not mixed.complete
    assert mixed.components == (rust, reference)
    assert mixed.rust_report is rust.rust_report
    assert mixed.errors == rust.errors
    assert "mixed" in str(mixed.table().title)
    combined = ValidationResult.from_results([rust, rust])
    assert combined.backend == "rust"
    assert combined.rust_report is None
    assert len(combined.components) == 2


def test_checked_io_and_validation_options(tmp_path: Path) -> None:
    """Both checked variants return findings, and raising is independently opt-in."""
    path = tmp_path / "doc.xml.gz"
    options = ValidationOptions.reference()
    with quiet():
        doc, result = read_sbml_checked(_DUPLICATE, validation_options=options)
        assert not result.is_valid()
        assert result.backend == "libsbml"
        assert result.complete
        assert (
            validate_doc(doc, options=options).errors
            == validate_doc(doc, validation_options=options).errors
        )
        with pytest.raises(TypeError, match="either options or validation_options"):
            validate_doc(doc, options, validation_options=options)
        xml, findings = write_sbml_checked(doc, validation_options=options)
        assert xml
        assert not findings.is_valid()
        output, checked = write_sbml_checked(doc, path, validation_options=options)
        assert output is None
        assert checked.errors == findings.errors
        with pytest.raises(SBMLValidationError) as err:
            read_sbml(path, raise_on_error=True, validation_options=options)
        assert err.value.result.backend == "libsbml"
        with pytest.raises(SBMLValidationError) as err:
            write_sbml(doc, raise_on_error=True)
        assert err.value.result.backend == "rust"
        assert read_sbml(_XML, raise_on_error=True).getModel().getId() == "m"
