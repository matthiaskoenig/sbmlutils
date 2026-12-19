"""Translate Rust screening findings without interpreting them as full validation."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

import libsbml

from sbmlutils.validation import (
    SBMLErrorInfo,
    ValidationOptions,
    ValidationResult,
    _file_uri,
    _print_report,
    validate_doc,
)

if TYPE_CHECKING:
    from types import ModuleType

    from sbmlutils.native import RustValidationReport


def _screening_result(report: RustValidationReport, version: int) -> ValidationResult:
    """Expose the same diagnostic getters for the partial Core profile."""
    result = ValidationResult()
    result.complete = False
    result.rust_report = report
    for item in report["findings"]:
        code = item["code"]
        error = item["severity"] == "error"
        rule = libsbml.SBMLError(code, 3, version)
        finding = SBMLErrorInfo(
            error_id=code,
            severity=libsbml.LIBSBML_SEV_ERROR
            if error
            else libsbml.LIBSBML_SEV_WARNING,
            severity_string="Error" if error else "Warning",
            category=rule.getCategory(),
            category_string=rule.getCategoryAsString(),
            line=item["line"],
            column=item["column"],
            message=item["message"],
            short_message=rule.getShortMessage() or item["message"],
            package="core",
        )
        (result.errors if error else result.warnings).append(finding)
    return result


def validate_source(
    core: ModuleType,
    xml: str,
    doc: libsbml.SBMLDocument,
    options: ValidationOptions,
    title: str,
) -> ValidationResult:
    """Check one snapshot. Keep reference findings separate from the Rust report."""
    start = time.perf_counter()
    report: RustValidationReport | None = None
    if doc.getLevel() == 3 and doc.getNumErrors() == 0 and doc.isSetModel():
        try:
            candidate: RustValidationReport = core.validate(xml)
        except ValueError:
            # Unsupported inputs and engine limits require the full validator.
            pass
        else:
            if (
                candidate.get("profile") == "sbml-core/1"
                and candidate.get("complete") is False
            ):
                report = candidate
    if (
        options.backend == "rust"
        and report is not None
        and not report["truncated"]
        and "hierarchy" not in report
        and all(
            doc.getPlugin(i).getPackageName() == "l3v2extendedmath"
            for i in range(doc.getNumPlugins())
        )
    ):
        result = _screening_result(report, doc.getVersion())
        _print_report(
            title, _file_uri(title), result, options, False, time.perf_counter() - start
        )
        return result

    result = validate_doc(doc, options, title)
    result.rust_report = report
    return result
