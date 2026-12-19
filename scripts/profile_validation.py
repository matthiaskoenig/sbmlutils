"""Profile native libSBML validation on fresh documents, excluding file I/O.

Run python scripts/profile_validation.py [model.xml] [--repeat 3]. Use
--case full under a native profiler or to compare two libSBML builds.
The other cases are independent probes. Their times overlap with full
validation and their diagnostics are not equivalent to full validation.
"""

import argparse
from pathlib import Path
from statistics import median
from time import process_time

import libsbml

from sbmlutils.console import console
from sbmlutils.resources import GALACTOSE_TISSUE_SBML


def measure(path: Path, case: str) -> dict[str, tuple[float, int | None]]:
    """Return CPU seconds and diagnostic counts for each native call."""
    doc = libsbml.readSBMLFromFile(str(path))
    if not doc.isSetModel() or any(
        doc.getError(i).getSeverity() >= libsbml.LIBSBML_SEV_ERROR
        for i in range(doc.getNumErrors())
    ):
        raise ValueError(f"Cannot profile {path}: {doc.getErrorLog().toString()}")

    if case == "derived-units":
        model = doc.getModel()
        start = process_time()
        model.populateListFormulaUnitsData()
        return {"populateListFormulaUnitsData": (process_time() - start, None)}

    # Explicitly enable every core check, including overdetermination.
    for category in (
        libsbml.LIBSBML_CAT_GENERAL_CONSISTENCY,
        libsbml.LIBSBML_CAT_IDENTIFIER_CONSISTENCY,
        libsbml.LIBSBML_CAT_MATHML_CONSISTENCY,
        libsbml.LIBSBML_CAT_OVERDETERMINED_MODEL,
        libsbml.LIBSBML_CAT_SBO_CONSISTENCY,
        libsbml.LIBSBML_CAT_MODELING_PRACTICE,
    ):
        doc.setConsistencyChecks(category, True)
    doc.setConsistencyChecks(libsbml.LIBSBML_CAT_UNITS_CONSISTENCY, case == "full")
    check = (
        doc.checkConsistencyWithStrictUnits if case == "full" else doc.checkConsistency
    )
    start = process_time()
    internal = doc.checkInternalConsistency()
    middle = process_time()
    diagnostics = check()
    end = process_time()
    return {
        "checkInternalConsistency": (middle - start, internal),
        check.__name__: (end - middle, diagnostics),
    }


def main() -> None:
    """Compare native validation stages using median CPU times."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    cases = ("full", "without-units", "derived-units")
    parser.add_argument("model", nargs="?", type=Path, default=GALACTOSE_TISSUE_SBML)
    parser.add_argument("--case", choices=cases)
    parser.add_argument("--repeat", type=int, default=1)
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("--repeat must be positive")

    console.print(f"libSBML {libsbml.getLibSBMLDottedVersion()}  {args.model}")
    selected = (args.case,) if args.case else cases
    for case in selected:
        runs = [measure(args.model, case) for _ in range(args.repeat)]
        for stage in runs[0]:
            seconds = median(run[stage][0] for run in runs)
            counts = {run[stage][1] for run in runs}
            if len(counts) != 1:
                raise RuntimeError(f"Inconsistent diagnostic counts for {stage}")
            count = counts.pop()
            suffix = "" if count is None else f"  {count} diagnostics"
            console.print(f"{case}  {stage}  {seconds:.4f} CPU s{suffix}")


if __name__ == "__main__":
    main()
