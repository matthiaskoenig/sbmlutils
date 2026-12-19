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


def _core_version(xml: str) -> int | None:
    """Identify unextended Core documents without constructing a libSBML tree.

    Only inspect the root. Unusual prologs, DTDs and package declarations
    go to the reader that understands document locations and package policy.
    """
    from xml.parsers import expat

    header = xml[:4096]
    if "<!DOCTYPE" in header:
        return None

    parser = expat.ParserCreate()
    version = None

    def root(name: str, attrs: dict[str, str]) -> None:
        nonlocal version
        parser.StartElementHandler = None
        if name.split(":")[-1] != "sbml" or attrs.get("level") != "3":
            return
        for key, value in attrs.items():
            if key.endswith(":required") or (
                key.startswith("xmlns:")
                and "/sbml/level3/" in value
                and not value.endswith("/core")
            ):
                return
        if attrs.get("version") in ("1", "2"):
            version = int(attrs["version"])

    parser.StartElementHandler = root
    try:
        parser.Parse(header, False)
    except (expat.ExpatError, LookupError, ValueError):
        return None
    return version


def validate_xml(
    core: ModuleType, xml: str, *, sources: dict[str, str] | None = None
) -> RustValidationReport:
    """Call the shared engine and verify the report contract at the boundary."""
    report: RustValidationReport = (
        core.validate(xml) if sources is None else core.validate(xml, sources=sources)
    )
    if report.get("profile") != "sbml-core/1" or report.get("complete") is not False:
        raise ValueError("Unexpected Rust validation contract")
    return report


def try_validate(
    core: ModuleType,
    xml: str,
    options: ValidationOptions,
    title: str,
    version: int | None = None,
) -> ValidationResult | None:
    """Run one native check or defer unsupported inputs to the reference reader."""
    start = time.perf_counter()
    if version is None:
        version = _core_version(xml)
        if version is None:
            return None
    try:
        report = validate_xml(core, xml)
    except ValueError:
        return None
    if report["truncated"] or "hierarchy" in report:
        return None
    result = _screening_result(report, version)
    _print_report(
        title, _file_uri(title), result, options, False, time.perf_counter() - start
    )
    return result
