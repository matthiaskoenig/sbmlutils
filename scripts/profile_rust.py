"""Measure the Rust backend on the Galactose tissue model."""

import argparse
import gc
import tempfile
from pathlib import Path
from statistics import median
from time import perf_counter

from sbmlutils.console import console, quiet
from sbmlutils.factory import create_model
from sbmlutils.native import edit_sbml, use_python, use_rust
from sbmlutils.parser import sbml_to_model
from sbmlutils.resources import GALACTOSE_TISSUE_SBML
from sbmlutils.validation import ValidationOptions


def main() -> None:
    """Compare extraction and emission, alternating order after one warm-up."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeat", type=int, default=5)
    parser.add_argument(
        "--validate", action="store_true", help="Validate every output with libSBML"
    )
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("--repeat must be positive")
    reference = ValidationOptions(backend="libsbml")
    source = GALACTOSE_TISSUE_SBML.read_text(encoding="utf-8")
    samples: dict[str, list[float]] = {}
    edits = [
        {"op": "set_parameter", "id": "r_h2oM", "value": 2e-10},
        {"op": "set_parameter", "id": "nu_f", "value": 11},
    ]
    with tempfile.TemporaryDirectory() as tmp, quiet():
        path = Path(tmp) / "model.xml"
        for i in range(args.repeat + 1):
            order = (True, False) if i % 2 else (False, True)
            for rust in order:
                label = "Rust" if rust else "Python"
                gc.collect()
                with use_rust() if rust else use_python() as session:
                    start = perf_counter()
                    model = sbml_to_model(source)
                    parsed = perf_counter()
                    params = {p.sid: p for p in model.parameters}
                    params["r_h2oM"].value = 2e-10
                    params["nu_f"].value = 11
                    changed = perf_counter()
                    create_model(
                        model,
                        path,
                        sbml_version=1,
                        validate=args.validate,
                        validation_options=reference,
                        raise_on_error=args.validate,
                    )
                    done = perf_counter()
                    if session and (session.reads, session.writes) != (1, 1):
                        raise RuntimeError(session.fallbacks)
                    del params, model
                if i:
                    samples.setdefault(f"{label} read", []).append(parsed - start)
                    samples.setdefault(f"{label} write", []).append(done - changed)
                    samples.setdefault(f"{label} total", []).append(done - start)
            start = perf_counter()
            edit_sbml(
                source, edits, validate=args.validate, validation_options=reference
            )
            elapsed = perf_counter() - start
            if i:
                samples.setdefault("Rust batch in memory", []).append(elapsed)
    for name in sorted(samples):
        console.print(f"{name:24} {1000 * median(samples[name]):9.2f} ms")


if __name__ == "__main__":
    main()
