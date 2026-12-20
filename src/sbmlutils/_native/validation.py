"""Translate Rust screening findings without interpreting them as full validation."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path
    from types import ModuleType

    from sbmlutils.native import RustDocument, RustValidationReport
    from sbmlutils.validation import ValidationOptions, ValidationResult


def _screening_result(report: RustValidationReport, version: int) -> ValidationResult:
    """Expose the same diagnostic getters for the partial Core profile."""
    from sbmlutils._libsbml import available, libsbml
    from sbmlutils.validation import (
        _SEV_ERROR,
        _SEV_WARNING,
        SBMLErrorInfo,
        ValidationResult,
    )

    result = ValidationResult()
    # The reference library supplies display labels only. Convert each rule
    # once even when thousands of elements share the same diagnostic.
    labels: dict[int, tuple[int, str, str]] = {}
    use_labels = bool(report["findings"]) and available()
    for item in report["findings"]:
        code = item["code"]
        error = item["severity"] == "error"
        if use_labels and code not in labels:
            rule = libsbml.SBMLError(code, 3, version)
            labels[code] = (
                rule.getCategory(),
                rule.getCategoryAsString(),
                rule.getShortMessage(),
            )
        # Rust supplies the rule ID and explanation, but no consistency
        # category. Use the generic SBML category (LIBSBML_CAT_SBML).
        category, category_string, short_message = labels.get(code, (3, "SBML", ""))
        finding = SBMLErrorInfo(
            error_id=code,
            severity=_SEV_ERROR if error else _SEV_WARNING,
            severity_string="Error" if error else "Warning",
            category=category,
            category_string=category_string,
            line=item["line"],
            column=item["column"],
            message=item["message"],
            short_message=short_message or item["message"],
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
    extended_report: bool = False,
    prepared: RustDocument | None = None,
) -> RustValidationReport:
    """Call the shared engine and verify the report contract at the boundary."""
    settings = options._rust_options() if options else {"specification": True}
    if extended_report and getattr(core, "VALIDATION_EXTENDED_REPORT", False):
        settings["extended_report"] = True
    profile = "sbml-core/1"
    if settings.get("specification"):
        if not getattr(core, "VALIDATION_SPECIFICATION", False):
            raise ValueError("This Rust wheel lacks the specification profile")
        profile = "sbml-specification/1"
    columns = {}
    incompatible: set[str] = set()
    if not getattr(core, "VALIDATION_PACKAGE_CORE_IDS", False):
        from sbmlutils._native.legacy_ids import package_snapshot, restore_columns

        xml, columns = package_snapshot(xml)
        if sources:
            # Older flatteners silently combine different Core versions. Let
            # Rust identify which missing documents were actually referenced.
            packages = tuple(getattr(core, "VALIDATION_PACKAGES", ()))
            version = _core_version(xml, packages)
            compatible = {}
            for key, value in sources.items():
                child = _core_version(value, packages)
                if version and child and child != version:
                    incompatible.add(key)
                else:
                    compatible[key] = package_snapshot(value)[0]
            sources = compatible
    report: RustValidationReport
    # Compare against the actual saved XML, including decompression and any
    # changes made after serialization. Never validate a stale snapshot.
    if prepared is not None and prepared.xml == xml:
        settings.setdefault("specification", False)
        report = prepared.validate(sources=sources, options=settings)
    elif settings:
        if not getattr(core, "VALIDATION_OPTIONS", False):
            raise ValueError("This Rust wheel does not support validation options")
        report = core.validate(xml, sources=sources, options=settings)
    else:
        report = (
            core.validate(xml)
            if sources is None
            else core.validate(xml, sources=sources)
        )
    if report.get("profile") != profile or not isinstance(report.get("complete"), bool):
        raise ValueError("Unexpected Rust validation contract")
    if columns:
        restore_columns(report, columns)
    if incompatible:
        for finding in report["findings"]:
            source = finding["message"].removeprefix(
                "External model source not supplied: "
            )
            if finding["code"] == 1090101 and source in incompatible:
                finding["code"] = 1020304
                finding["message"] = (
                    f"External model {source} has a different SBML version."
                )
    return report


def try_validate(
    core: ModuleType,
    xml: str,
    options: ValidationOptions,
    title: str,
    *,
    source_path: Path | None = None,
    location: str = "",
    max_bytes: int | None = None,
    allow_external_models: bool = True,
    prepared: RustDocument | None = None,
) -> ValidationResult | None:
    """Run one native check or defer unsupported inputs to the reference reader."""
    from sbmlutils.validation import _file_uri, _print_report

    start = time.perf_counter()
    packages = (
        tuple(getattr(core, "VALIDATION_PACKAGES", ())) if options.rust_packages else ()
    )
    version = _core_version(xml, packages)
    if version is None:
        return None

    sources = None
    if "externalModelDefinition" in xml and (
        options.comp_flat_model
        or options.specification_checks
        or not allow_external_models
    ):
        from sbmlutils._native.sources import document_path, external_sources

        sources = external_sources(
            xml,
            source_path or document_path(location),
            max_bytes=max_bytes,
            allow_external_models=allow_external_models,
        )
    try:
        report = validate_xml(
            core,
            xml,
            sources=sources,
            options=options,
            extended_report=True,
            prepared=prepared,
        )
    except ValueError:
        return None
    # Older providers skip FBC v3 key-value pairs stored in annotations when
    # resolving comp references. Keep external models on the bounded path.
    if (
        not getattr(core, "VALIDATION_PACKAGE_CORE_IDS", False)
        and "http://sbml.org/fbc/keyvaluepair" in xml
        and "externalModelDefinition" not in xml
        and any(item["code"] in (1020702, 1020704) for item in report["findings"])
    ):
        return None
    hierarchy = report.get("hierarchy")
    if report["truncated"]:
        return None
    result = _screening_result(report, version)
    if (
        hierarchy is not None
        and hierarchy["status"] != "flattened"
        and not result.errors
    ):
        # Some providers return only a hierarchy status. Never treat a missing
        # dependency or an uninstantiable model as a successful validation.
        from sbmlutils.validation import _SEV_ERROR, SBMLErrorInfo

        if hierarchy["status"] == "unresolved":
            code, message = 1090101, f"Unresolved comp source: {hierarchy['source']}"
        else:
            code, message = 1090104, hierarchy["message"]
        result.errors.append(
            SBMLErrorInfo(
                error_id=code,
                severity=_SEV_ERROR,
                severity_string="Error",
                category=7,  # LIBSBML_CAT_GENERAL_CONSISTENCY
                category_string="SBML component consistency",
                line=0,
                column=0,
                message=message,
                short_message=message,
                package="comp",
            )
        )
    result._set_coverage(
        options, hierarchy is not None or "/comp/version" in xml, report
    )
    _print_report(
        title,
        _file_uri(title),
        result,
        options,
        time.perf_counter() - start,
    )
    return result
