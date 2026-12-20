"""Exercise Rust screening and rich diagnostics without python-libsbml."""

import subprocess
import sys


def test_rust_validation_without_libsbml() -> None:
    """Check clean and invalid XML in a process which cannot import libSBML."""
    code = '''
import sys
sys.modules["libsbml"] = None

from rich.console import Console
from sbmlutils.console import quiet
from sbmlutils.io import validate_sbml
from sbmlutils.validation import ValidationOptions, error_string

xml = """<sbml xmlns="http://www.sbml.org/sbml/level3/version2/core" level="3" version="2">
<model id="m"><listOfParameters>
<parameter id="k" units="second" constant="true" value="2"/>
</listOfParameters></model></sbml>"""
bad = xml.replace(' units="second"', '').replace(' value="2"', '')
with quiet():
    clean = validate_sbml(xml, allow_external_models=False)
    result = validate_sbml(bad, ValidationOptions(log_errors=False), allow_external_models=False)
assert clean.is_perfect() and not result.is_valid()
for report in (clean, result):
    assert report.backend == "rust" and not report.complete
    assert report.rust_report and report.rust_report["profile"] == "sbml-specification/1"
    assert "specification" in report.enabled_checks
error = next(e for e in result.errors if e.getErrorId() == 20702)
assert error.isError() and not error.isFatal() and not error.isWarning()
assert error.getLine() == 3 and error.getColumn() > 0
assert error.getSeverity() == 2 and error.getShortMessage() == error.getMessage()
assert error_string(error)[0].count(error.getMessage()) == 1
warning = next(e for e in result.warnings if e.getErrorId() == 80702)
assert warning.isWarning() and not warning.isInfo() and not warning.isError()
assert warning.getSeverity() == 1
console = Console(width=130)
with console.capture() as capture:
    console.print(result)
    result.show(max_per_error=1, console=console)
rendered = capture.get()
assert "Partial Rust screening" in rendered and "20702" in rendered and "80702" in rendered

# An explicit reference check must never silently use the partial profile.
try:
    validate_sbml(xml, ValidationOptions(backend="libsbml"))
except ImportError as error:
    assert "sbmlutils[libsbml]" in str(error)
else:
    raise AssertionError("Reference check succeeded without libSBML")
'''
    subprocess.run([sys.executable, "-c", code], check=True)
