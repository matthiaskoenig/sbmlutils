"""Translate Rust screening findings without interpreting them as full validation."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from types import ModuleType

    from sbmlutils.native import RustValidationReport
    from sbmlutils.validation import ValidationOptions, ValidationResult


def _screening_result(report: RustValidationReport, version: int) -> ValidationResult:
    """Expose the same diagnostic getters for the partial Core profile."""
    import libsbml

    from sbmlutils.validation import SBMLErrorInfo, ValidationResult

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
            package=item.get("package", "core"),
        )
        (result.errors if error else result.warnings).append(finding)
    return result


def _core_version(xml: str, packages: tuple[str, ...] = ()) -> int | None:
    """Identify supported Level 3 documents without constructing a libSBML tree.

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
            if key.endswith(":required"):
                if attrs.get("xmlns:" + key.split(":")[0]) not in packages:
                    return
            elif (
                key.startswith("xmlns:")
                and "/sbml/level3/" in value
                and not value.endswith("/core")
                and value not in packages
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
    core: ModuleType,
    xml: str,
    *,
    sources: dict[str, str] | None = None,
    options: ValidationOptions | None = None,
) -> RustValidationReport:
    """Call the shared engine and verify the report contract at the boundary."""
    settings = options._rust_options() if options else {}
    profile = "sbml-core/1"
    if settings.get("specification"):
        if not getattr(core, "VALIDATION_SPECIFICATION", False):
            raise ValueError("This Rust wheel lacks the specification profile")
        profile = "sbml-specification/1"
    if settings:
        if not getattr(core, "VALIDATION_OPTIONS", False):
            raise ValueError("This Rust wheel does not support validation options")
        report: RustValidationReport = core.validate(
            xml, sources=sources, options=settings
        )
    else:
        report = (
            core.validate(xml)
            if sources is None
            else core.validate(xml, sources=sources)
        )
    if report.get("profile") != profile or report.get("complete") is not False:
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
    from sbmlutils.validation import _file_uri, _print_report

    start = time.perf_counter()
    if version is None:
        packages = (
            tuple(getattr(core, "VALIDATION_PACKAGES", ()))
            if options.rust_packages
            else ()
        )
        if packages and "externalModelDefinition" in xml:
            return None
        version = _core_version(xml, packages)
        if version is None:
            return None
    try:
        report = validate_xml(core, xml, options=options)
    except ValueError:
        return None
    hierarchy = report.get("hierarchy")
    if report["truncated"] or (
        hierarchy is not None
        and (not options.rust_packages or hierarchy["status"] != "flattened")
    ):
        return None
    result = _screening_result(report, version)
    _print_report(
        title,
        _file_uri(title),
        result,
        options,
        hierarchy is not None,
        time.perf_counter() - start,
    )
    return result
