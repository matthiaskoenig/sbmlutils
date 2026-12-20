"""Measure imports, parsing, validation and reporting in fresh processes.

Run ``python scripts/performance_report.py --size 10000`` from an installed
checkout. Output is JSON; Unix peak RSS includes native library allocations.
Timing thresholds are deliberately left to the calling benchmark environment.
"""

import argparse
import importlib
import json
import logging
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from sbmlutils.console import console, quiet

CASES = (
    "import_io",
    "import_factory",
    "import_parser",
    "parse_model",
    "sid_lookup",
    "annotate_exact",
    "validate_default",
    "validate_full",
    "validate_fast",
    "report_html",
)


def peak_memory_mib() -> float | None:
    """Read peak process RSS, including native allocations, where available."""
    try:
        import resource
    except ImportError:
        return None
    divisor = 1024**2 if sys.platform == "darwin" else 1024
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / divisor


def measure(case: str, size: int) -> dict[str, object]:
    """Measure one workflow after preparing its synthetic model."""
    logging.disable(logging.CRITICAL)
    if case.startswith("import_"):
        module = "sbmlutils." + case.removeprefix("import_")
        started = time.perf_counter()
        importlib.import_module(module)
        return {
            "case": case,
            "seconds": time.perf_counter() - started,
            "peak_memory_mib": peak_memory_mib(),
        }

    if case == "sid_lookup":
        from sbmlutils.factory import Model, Parameter

        definition = Model(
            "benchmark", parameters=[Parameter(f"p{k}", k) for k in range(size)]
        )
        keys = [p.sid for p in definition.parameters]
        before = peak_memory_mib()
        started = time.perf_counter()
        definition[keys[0]]
        indexed = time.perf_counter()
        for key in keys:
            definition[key]
        looked_up = time.perf_counter()
        group = definition.parameters
        for key in keys:
            group[key]
        finished = time.perf_counter()
        return {
            "case": case,
            "elements": size,
            "index_seconds": indexed - started,
            "model_seconds_per_lookup": (looked_up - indexed) / size,
            "collection_seconds_per_lookup": (finished - looked_up) / size,
            "before_peak_memory_mib": before,
            "peak_memory_mib": peak_memory_mib(),
        }

    import libsbml

    from sbmlutils.validation import ValidationOptions, validate_doc

    doc = libsbml.SBMLDocument(3, 2)
    model = doc.createModel()
    model.setId("benchmark")
    if case == "annotate_exact":
        from sbmlutils.metadata.annotator import ExternalAnnotation, annotate_sbml_doc

        doc.enablePackage(libsbml.FbcExtension.getXmlnsL3V1V2(), "fbc", True)
        rows = []
        for k in range(size):
            model.createSpecies().setId(f"S{k}")
            rows.append(
                ExternalAnnotation(
                    {
                        "pattern": f"^S{k}$",
                        "sbml_type": "species",
                        "annotation_type": "charge",
                        "resource": "-2",
                    }
                )
            )
    else:
        for k in range(size):
            parameter = model.createParameter()
            parameter.setId(f"p{k}")
            parameter.setValue(k)
            parameter.setConstant(True)
            parameter.setUnits("dimensionless")

    if case == "parse_model":
        from sbmlutils.parser import sbml_to_model

        xml = libsbml.writeSBMLToString(doc)

    before = peak_memory_mib()
    started = time.perf_counter()
    if case.startswith("validate_"):
        if case == "validate_fast":
            options = ValidationOptions.fast(log_errors=False)
        elif case == "validate_full":
            options = ValidationOptions.reference(log_errors=False)
        else:
            options = ValidationOptions(log_errors=False)
        result = validate_doc(doc, options)
        if not result.is_valid():
            raise RuntimeError("The benchmark model did not validate")
    elif case == "annotate_exact":
        annotate_sbml_doc(doc, rows)
    elif case == "parse_model":
        parsed = sbml_to_model(xml)
        if len(parsed.parameters) != size:
            raise RuntimeError("The parser lost parameters")
    else:
        from sbmlutils.io import create_report

        with TemporaryDirectory() as directory:
            path = Path(directory) / "benchmark.xml"
            libsbml.writeSBMLToFile(doc, str(path))
            create_report(path)

    elapsed = time.perf_counter() - started
    if case == "annotate_exact" and any(
        species.getPlugin("fbc").getCharge() != -2
        for species in model.getListOfSpecies()
    ):
        raise RuntimeError("The annotator missed a target")
    return {
        "case": case,
        "elements": size,
        "seconds": elapsed,
        "before_peak_memory_mib": before,
        "peak_memory_mib": peak_memory_mib(),
    }


def main() -> None:
    """Run each case in a fresh process to isolate imports and peak RSS."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--size", type=int, default=4000)
    parser.add_argument("--case", choices=CASES)
    args = parser.parse_args()
    if args.size < 1:
        parser.error("--size must be positive")
    if args.case is not None:
        # machine readable for the parent process, which parses the line
        with quiet():
            measurement = measure(args.case, args.size)
        sys.stdout.write(json.dumps(measurement) + "\n")
        return
    measurements = []
    for case in CASES:
        result = subprocess.run(
            [
                sys.executable,
                str(Path(__file__).resolve()),
                "--case",
                case,
                "--size",
                str(args.size),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        measurements.append(json.loads(result.stdout))
    console.print_json(data=measurements)


if __name__ == "__main__":
    main()
