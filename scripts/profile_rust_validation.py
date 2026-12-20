"""Measure partial Rust checks against full libSBML validation on identical XML."""

import argparse
from collections import Counter
from dataclasses import replace
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

import libsbml
from defusedxml import ElementTree
from sbmlsim_core import flatten_comp

from sbmlutils.console import console, quiet
from sbmlutils.factory.comp import flatten_sbml_doc
from sbmlutils.io import files, read_sbml, validate_sbml
from sbmlutils.native import RustValidationReport, validate_document
from sbmlutils.resources import GALACTOSE_TISSUE_SBML, SBML_TESTSUITE_DIR
from sbmlutils.validation import ValidationOptions, ValidationResult

type Findings = Counter[tuple[int, str]]


def _findings(report: RustValidationReport | ValidationResult) -> Findings:
    """Compare rule and severity with multiplicity within one document."""
    if isinstance(report, ValidationResult):
        return Counter(
            (item.error_id, item.severity_string.lower())
            for item in report.errors + report.warnings
        )
    return Counter((item["code"], item["severity"]) for item in report["findings"])


def _validate(xml: str, options: ValidationOptions | None = None) -> ValidationResult:
    with quiet():
        return validate_sbml(xml, options, allow_external_models=False)


def _reference(xml: str) -> ValidationResult:
    return _validate(xml, ValidationOptions(backend="libsbml"))


def _shared(xml: str) -> ValidationResult:
    return _validate(xml, ValidationOptions(specification_checks=False))


def _fast(xml: str) -> ValidationResult:
    return _validate(xml, ValidationOptions.fast())


def _benchmark(model: Path, repeat: int) -> None:
    xml = files.read_text(model)
    calls = [
        ("Rust default", validate_document),
        ("API default", _validate),
        ("API shared", _shared),
        ("API fast", _fast),
        ("libSBML full", _reference),
    ]
    engines: dict[str, str] = {}
    times: dict[str, list[float]] = {label: [] for label, _ in calls}
    baseline: dict[str, Findings] = {}
    for i in range(repeat + 1):
        for label, check in calls:
            start = perf_counter()
            result = check(xml)
            elapsed = perf_counter() - start
            if isinstance(result, ValidationResult):
                engines[label] = result.backend
            findings = _findings(result)
            if baseline.setdefault(label, findings) != findings:
                raise RuntimeError(f"Inconsistent findings from {label}")
            if i:
                times[label].append(1000 * elapsed)
        calls.reverse()
    if baseline["API default"] != baseline["Rust default"]:
        raise RuntimeError("The high-level API lost specification findings")
    if baseline["API shared"] != baseline["libSBML full"]:
        raise RuntimeError("Common checks disagree with libSBML")
    quick = replace(ValidationOptions.fast(), specification_checks=False)
    if _findings(_validate(xml, quick)) != _findings(
        _validate(xml, replace(quick, backend="libsbml"))
    ):
        raise RuntimeError("Fast validation disagrees with the same libSBML checks")
    console.print(f"{model.name}  {repeat} measured repetitions after warm-up")
    for label, samples in times.items():
        console.print(
            f"{label:16} {median(samples):9.2f} ms  {baseline[label].total()} findings  {engines.get(label, 'rust')}"
        )
    console.print("The checks have different coverage. File I/O is excluded.")


def _fixture_sources(path: Path, xml: str) -> dict[str, str]:
    """Allow only named sibling fixtures before enabling libSBML resolution."""
    version = path.stem.rsplit("-", 1)[-1]
    sources = {
        file.name: files.read_text(file)
        for file in path.parent.glob(f"*-{version}.xml")
        if file != path and not file.is_symlink()
    }
    # The V1 auxiliary XML in these two cases uses the original unversioned
    # name. Supply the vendored V1 file under that name for both validators.
    if version == "l3v1" and path.parent.name in {"01167", "01168"}:
        sources["enzyme_model.xml"] = sources["enzyme_model-l3v1.xml"]
    for text in [xml, *sources.values()]:
        for node in ElementTree.fromstring(text).iter():
            for key, value in node.attrib.items():
                if key == "{http://www.w3.org/XML/1998/namespace}base" or (
                    key.split("}")[-1] == "source" and value not in sources
                ):
                    raise ValueError(f"Unexpected reference in {path.name}: {value}")
    return sources


def _composition_reference(xml: str, sources: dict[str, str]) -> tuple[Findings, str]:
    """Give libSBML a private directory with exactly the same source map."""
    with TemporaryDirectory() as folder, quiet():
        for name, text in sources.items():
            (Path(folder) / name).write_text(text, encoding="utf-8")
        main = Path(folder) / "main.xml"
        main.write_text(xml, encoding="utf-8")
        reference = _findings(validate_sbml(main, ValidationOptions(backend="libsbml")))
        flat = flatten_sbml_doc(read_sbml(main), leave_ports=False)
        return reference, libsbml.writeSBMLToString(flat)


def _sweep(*, check: bool) -> None:
    paths = sorted((SBML_TESTSUITE_DIR / "semantic").glob("*/*-sbml-l3v[12].xml"))
    if not paths:
        raise FileNotFoundError("The semantic SBML suite requires a source checkout")
    matched: Findings = Counter()
    extra: Findings = Counter()
    missed: Findings = Counter()
    differences: list[str] = []
    incomplete: list[str] = []
    flat_differences: list[str] = []
    flattener_differences: list[str] = []
    # Compare diagnostic multiplicities on the common rule set. Keep the
    # stricter default in the sweep and check its verdict independently.
    shared = ValidationOptions(specification_checks=False)
    fast = replace(shared, units_consistency=False)
    native_fast = additional = 0
    fast_reference = replace(ValidationOptions.fast(), backend="libsbml")
    flattened = external = native_defaults = 0
    for path in paths:
        xml = files.read_text(path)
        case = path.stem
        sources: dict[str, str] = {}
        reference_flat = None
        if "listOfSubmodels" in xml or "listOfModelDefinitions" in xml:
            sources = _fixture_sources(path, xml)
            reference, reference_flat = _composition_reference(xml, sources)
            external += bool(sources)
        else:
            reference = _findings(_reference(xml))

        if sources:
            result = validate_document(xml, sources=sources, validation_options=shared)
            strict = validate_document(xml, sources=sources)
        else:
            common = _shared(xml)
            default = _validate(xml)
            if common.rust_report is None or default.rust_report is None:
                incomplete.append(f"{case} (native validation fell back)")
                continue
            native_defaults += 1
            result = common.rust_report
            strict = default.rust_report
            if _findings(default) != _findings(strict) or _findings(
                common
            ) != _findings(result):
                raise RuntimeError(f"Lost Rust findings in the Python API for {case}")
            quick = _validate(xml, fast)
            if quick.backend != "rust":
                incomplete.append(f"{case} (unit checks disabled)")
            else:
                native_fast += 1
                if _findings(quick) != _findings(_validate(xml, fast_reference)):
                    differences.append(f"{case} (unit checks disabled)")
        rust = _findings(result)
        extended = _findings(strict)
        if extended != reference:
            additional += 1
        if (
            strict["truncated"]
            or (strict.get("hierarchy") or {}).get("status", "flattened") != "flattened"
        ):
            incomplete.append(f"{case} (specification)")
        if any(severity == "error" for _, severity in reference) != any(
            severity == "error" for _, severity in extended
        ):
            differences.append(f"{case} (specification verdict)")
        if rust != reference:
            differences.append(case)
        matched.update(rust & reference)
        extra.update(rust - reference)
        missed.update(reference - rust)
        hierarchy = result.get("hierarchy")
        if result["truncated"] or (reference_flat is None) != (hierarchy is None):
            incomplete.append(case)
            continue
        if hierarchy is None or reference_flat is None:
            continue
        if hierarchy["status"] != "flattened":
            incomplete.append(case)
            continue
        flattened += 1
        # Run both validators on each flattener's output. Conversion factors
        # can be represented inline or as separate helper parameters.
        flat = flatten_comp(xml, sources=sources.__getitem__)
        standalone = validate_document(flat, validation_options=shared)
        if _findings(hierarchy["report"]) != _findings(standalone):
            flattener_differences.append(case)
        if standalone["truncated"] or _findings(standalone) != _findings(
            _reference(flat)
        ):
            flat_differences.append(f"{case} (Rust XML)")
        independent = validate_document(reference_flat, validation_options=shared)
        if independent["truncated"] or _findings(independent) != _findings(
            _reference(reference_flat)
        ):
            flat_differences.append(f"{case} (libSBML XML)")
    console.print(
        f"{len(paths)} source documents including {external} external cases, "
        f"{len(differences)} with differing counts, {len(incomplete)} incomplete"
    )
    console.print(f"{native_defaults} documents validated through the default Rust API")
    console.print(f"{additional} documents with different specification findings")
    console.print(
        f"Compared {native_fast} Rust checks without unit analysis with libSBML"
    )
    console.print(
        f"{matched.total()} matched by code and severity, "
        f"{missed.total()} libSBML only, {extra.total()} Rust only"
    )
    for severity in ("error", "warning"):
        count = sum(n for (_, key), n in matched.items() if key == severity)
        console.print(f"{count} matched {severity}s")
    console.print(
        f"{flattened} hierarchies with both flatteners, {len(flat_differences)} differing reports"
    )
    for label, counts in [("libSBML only", missed), ("Rust only", extra)]:
        if counts:
            console.print(label, counts.most_common(12))
    for label, cases in [
        ("Source differences", differences),
        ("Internal vs installed flattener findings", flattener_differences),
        ("Flattened differences", flat_differences),
        ("Truncated or unresolved", incomplete),
    ]:
        if cases:
            console.print(label, cases[:20])
    if check and (
        not native_defaults
        or differences
        or flattener_differences
        or flat_differences
        or incomplete
    ):
        raise SystemExit("Rust diagnostic comparison failed")


def main() -> None:
    """Run a benchmark or the offline diagnostic sweep."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", nargs="?", type=Path, default=GALACTOSE_TISSUE_SBML)
    parser.add_argument("--repeat", type=int, default=5)
    parser.add_argument(
        "--semantic", action="store_true", help="Compare Level 3 Versions 1 and 2"
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Fail on differences in shared checks or default verdicts, truncation or unresolved composition",
    )
    args = parser.parse_args()
    if args.check and not args.semantic:
        parser.error("--check requires --semantic")
    if args.repeat < 1:
        parser.error("--repeat must be positive")
    console.print(f"Reference libSBML {libsbml.getLibSBMLDottedVersion()}")
    if args.semantic:
        _sweep(check=args.check)
    else:
        _benchmark(args.model, args.repeat)


if __name__ == "__main__":
    main()
