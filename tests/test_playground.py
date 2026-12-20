"""Model generation and untrusted XML input in the documentation scratchpad."""

import re

import libsbml
import pytest
from defusedxml.common import DTDForbidden

from scripts.build_playground import examples
from scripts.playground_runner import CHECKS, run_cell


@pytest.mark.parametrize(("name", "code"), examples().items())
def test_example(name: str, code: str) -> None:
    """Check each definition, including the deliberate unit diagnostics."""
    result = run_cell(code).output()
    doc = libsbml.readSBMLFromString(result["sbml"])
    assert doc.getLevel() == 3
    assert doc.getModel().getId() in result["report"]
    assert doc.getNumErrors() == 0
    assert bool(result["errors"]) == (name == "Minimal model")
    assert len(result["findings"]) == result["errors"] + result["warnings"]


def test_validation_options() -> None:
    """Recheck a document without losing output or accumulating diagnostics."""
    snapshot = run_cell(examples()["Minimal model"] + '\nprint("once")')
    full = snapshot.output()
    assert full["errors"]
    assert full["backend"] == "rust"
    assert "units" not in full["skipped"]
    snapshot.revalidate(["units_consistency", "mathml_consistency"])
    partial = snapshot.output()
    assert partial["skipped"][:2] == ["mathml", "units"]
    assert not partial["findings"]
    assert partial["messages"] == "once\n"
    assert partial["sbml"] == full["sbml"]
    snapshot.revalidate([])
    assert snapshot.output()["findings"] == full["findings"]
    with pytest.raises(ValueError, match="Unknown validation check"):
        snapshot.revalidate(["backend"])


def test_validation_on_upload() -> None:
    """Apply selected checks to an uploaded model from the first run."""
    xml = run_cell(examples()["Minimal model"]).output()["sbml"]
    snapshot = run_cell("model = uploaded", xml, disabled=CHECKS)
    assert not snapshot.result.enabled_checks
    assert not snapshot.result.complete
    assert not snapshot.result.error_count
    snapshot.revalidate([])
    assert snapshot.result.error_count


def test_separate_runs() -> None:
    """Keep local edits, output and Python variables scoped to one cell."""
    code = examples()["Decay"] + '\nmodel["k"].value = 0.25\nprint("test")'
    snapshot = run_cell(code)
    result = snapshot.output(dark=True, width=40)
    assert "k=0.25" in re.sub("<[^>]+>", "", snapshot.report(dark=False, width=72))
    assert 'value="0.25"' in result["sbml"]
    assert result["messages"] == "test\n"
    assert "k=0.25" in re.sub("<[^>]+>", "", result["report"])
    assert result["symbols"]["model.parameter"] == ["k"]
    assert result["symbols"]["model.reaction"] == ["loss"]
    with pytest.raises(TypeError, match="Assign a factory Model"):
        run_cell("pass")
    with pytest.raises(NameError, match="uploaded"):
        run_cell("model = uploaded")


def test_upload() -> None:
    """Preserve the document and treat names as data, including Python and HTML."""
    generated = run_cell(examples()["Decay"]).output()["sbml"]
    code = """model = uploaded.edit([{"op":"set_name", "id":"k", "name":"<script>bad()</script>"}])"""
    result = run_cell(code, generated).output()
    assert "&lt;script&gt;" in result["sbml"]
    assert "<script>" not in result["report"]
    assert "bad()" not in run_cell("model = uploaded", generated).output()["sbml"]


def test_legacy() -> None:
    """Strictly convert legacy files before the user's edits."""
    legacy = """<?xml version="1.0" encoding="UTF-8"?>
<sbml xmlns="http://www.sbml.org/sbml/level2/version4" level="2" version="4">
  <model id="old"/>
</sbml>"""
    result = run_cell("model = uploaded", legacy).output()
    assert 'level="3" version="2"' in result["sbml"]
    assert "Converted a copy" in result["messages"]


def test_untrusted_xml() -> None:
    """Reject DTDs, non-SBML input and external comp models before execution."""
    with pytest.raises(DTDForbidden):
        run_cell("raise AssertionError", "<!DOCTYPE sbml><sbml/>")
    with pytest.raises(ValueError, match="SBML root"):
        run_cell("raise AssertionError", "<anything/>")
    comp = """<?xml version="1.0" encoding="UTF-8"?>
<sbml xmlns="http://www.sbml.org/sbml/level3/version1/core" level="3" version="1"
      xmlns:comp="http://www.sbml.org/sbml/level3/version1/comp/version1" comp:required="true">
  <model id="parent"/>
  <comp:listOfExternalModelDefinitions>
    <comp:externalModelDefinition comp:id="child" comp:source="missing.xml"/>
  </comp:listOfExternalModelDefinitions>
</sbml>"""
    with pytest.raises(ValueError, match=r"external|External"):
        run_cell("raise AssertionError", comp)
