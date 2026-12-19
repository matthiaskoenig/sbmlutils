"""Test SBML validation."""

import gc
import logging
import re
from pathlib import Path

import libsbml
import pytest
from rich.console import Console

from sbmlutils.io.sbml import (
    ValidationOptions,
    ValidationResult,
    read_sbml,
    validate_sbml,
)
from sbmlutils.resources import (
    BASIC_SBML,
    DEMO_SBML,
    GALACTOSE_SINGLECELL_SBML,
    VDP_SBML,
)
from sbmlutils.validation import (
    SBMLErrorInfo,
    ScopedLossCollector,
    _file_uri,
    error_string,
    finding_text,
    validate_doc,
)


def test_modeling_practice_can_be_disabled() -> None:
    """The modeling-practice flag disables that category of warnings."""
    doc = libsbml.SBMLDocument(3, 2)
    model = doc.createModel()
    model.setId("m")
    parameter = model.createParameter()
    parameter.setId("p")
    parameter.setConstant(True)
    enabled = validate_doc(doc, ValidationOptions(log_errors=False))
    disabled = validate_doc(
        doc, ValidationOptions(log_errors=False, modeling_practice=False)
    )
    assert any(
        w.category == libsbml.LIBSBML_CAT_MODELING_PRACTICE for w in enabled.warnings
    )
    assert not any(
        w.category == libsbml.LIBSBML_CAT_MODELING_PRACTICE for w in disabled.warnings
    )


def test_fast_validation_preserves_non_unit_checks() -> None:
    """The fast preset only disables units, rather than structural validation."""
    options = ValidationOptions.fast(log_errors=False)
    assert not options.units_consistency
    assert options.general_consistency
    assert options.identifier_consistency
    assert options.internal_consistency
    assert options.mathml_consistency
    assert not options.log_errors


@pytest.mark.parametrize(
    ("sbml_path", "ucheck", "n_all"),
    [
        (DEMO_SBML, True, 0),
        (GALACTOSE_SINGLECELL_SBML, True, 0),
        (BASIC_SBML, True, 0),
        (VDP_SBML, False, 0),
    ],
)
def test_sbml_validation(sbml_path: Path, ucheck: bool, n_all: int) -> None:
    """Test SBML validation."""
    v_results = validate_sbml(
        source=sbml_path, validation_options=ValidationOptions(units_consistency=ucheck)
    )
    assert v_results
    assert n_all == v_results.all_count


@pytest.mark.parametrize(
    "options",
    [
        ValidationOptions(),
        ValidationOptions(internal_consistency=False),
        ValidationOptions(log_errors=False),
        ValidationOptions(general_consistency=False),
        ValidationOptions(identifier_consistency=False),
        ValidationOptions(mathml_consistency=False),
        ValidationOptions(units_consistency=False),
        ValidationOptions(sbo_consistency=False),
        ValidationOptions(overdetermined_model=False),
        ValidationOptions(modeling_practice=False),
    ],
)
def test_sbml_validation_options(options: ValidationOptions) -> None:
    """Test options for SBML validation."""
    v_results: ValidationResult = validate_sbml(
        source=DEMO_SBML, validation_options=options
    )
    assert v_results


_SBML_TEMPLATE = """<?xml version="1.0" encoding="UTF-8"?>
<sbml xmlns="http://www.sbml.org/sbml/level3/version2/core" level="3" version="2">
<model id="{model_id}"{attributes}/>
</sbml>"""


def _error_ids(result: ValidationResult) -> list[int]:
    """Get the ids of the errors of a result."""
    return [error.getErrorId() for error in result.errors]


def test_validation_reports_read_errors_once() -> None:
    """A read error is part of the result, exactly once."""
    sbml = _SBML_TEMPLATE.format(model_id="m", attributes=' foo="1"')
    # the result refers to the error log of the document, which has to stay alive
    doc = read_sbml(sbml, promote=False, validate=False)
    result = validate_doc(doc, ValidationOptions(log_errors=False))
    assert _error_ids(result) == [libsbml.AllowedAttributesOnModel]
    assert not result.is_valid()


def test_validation_reports_new_errors_of_each_check() -> None:
    """The errors of a check are the ones it added to the log, not the first ones.

    The internal consistency check finds the read-time error again, so it is
    reported by the read and by the check.
    """
    sbml = _SBML_TEMPLATE.format(model_id="1m", attributes="")
    doc = read_sbml(sbml, promote=False, validate=False)
    assert doc.getNumErrors() == 1
    result = validate_doc(doc, ValidationOptions(log_errors=False))
    # the read error once, the internal consistency check adds its own
    assert result.error_count == 2
    assert result.warning_count == 0


def test_validation_of_valid_model_has_no_errors() -> None:
    """A valid model reports nothing."""
    result = validate_sbml(DEMO_SBML, ValidationOptions(log_errors=False))
    assert result.is_perfect()


@pytest.mark.parametrize(
    ("path", "uri"),
    [
        ("/home/user/model.xml", "file:///home/user/model.xml"),
        ("C:\\models\\model.xml", "file:///C:/models/model.xml"),
        ("C:/models/model.xml", "file:///C:/models/model.xml"),
        ("https://example.org/model.xml", "https://example.org/model.xml"),
        ("file:///tmp/model.xml", "file:///tmp/model.xml"),
        ("<SBMLDocument object at 0x1>", "<SBMLDocument object at 0x1>"),
        ("model.xml", "model.xml"),
    ],
)
def test__file_uri(path: str, uri: str) -> None:
    """Paths, including windows paths, become file URIs, other titles stay."""
    assert _file_uri(path) == uri


def test_scoped_loss_collector_reports_remaining_groups_on_failure(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A group which fails to report does not lose the others."""
    reported: list[str] = []

    def report(key: str, _value: int) -> None:
        if key == "b":
            raise ValueError("cannot report b")
        reported.append(key)

    collector: ScopedLossCollector[str, int] = ScopedLossCollector(
        "test_losses", report
    )
    with (
        caplog.at_level(logging.ERROR, logger="sbmlutils.validation"),
        collector.scope(),
    ):
        for key in ("a", "b", "c"):
            assert collector.group(key, lambda: 1) == 1
    assert reported == ["a", "c"]
    assert "b" in caplog.text


def test_scoped_loss_collector_does_not_mask_body_exception() -> None:
    """The exception of the body propagates even if reporting fails."""

    def report(_key: str, _value: int) -> None:
        raise ValueError("cannot report")

    collector: ScopedLossCollector[str, int] = ScopedLossCollector(
        "test_losses", report
    )

    def body() -> None:
        with collector.scope():
            collector.group("a", lambda: 1)
            raise KeyError("body")

    with pytest.raises(KeyError):
        body()


def test_validation_result_outlives_the_document() -> None:
    """The errors of a result are snapshots, not references into a freed log."""
    sbml = _SBML_TEMPLATE.format(model_id="m", attributes=' foo="1"')
    result = validate_sbml(sbml, ValidationOptions(log_errors=False))
    gc.collect()
    assert _error_ids(result) == [libsbml.AllowedAttributesOnModel]
    assert "foo" in result.errors[0].getMessage()
    assert result.errors[0].getSeverity() == libsbml.LIBSBML_SEV_ERROR


def test_read_errors_are_reported_once(
    caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    """With `validate` the read errors are printed by the validation only.

    Without it they are logged, as the errors of a read which went wrong.
    """
    sbml = _SBML_TEMPLATE.format(model_id="m", attributes=' foo="1"')
    message = "Invalid attribute found on the Model object"
    with caplog.at_level(logging.ERROR, logger="sbmlutils"):
        read_sbml(sbml, promote=False, validate=True)
    assert capsys.readouterr().out.count(message) == 1
    assert message not in caplog.text

    caplog.clear()
    with caplog.at_level(logging.ERROR, logger="sbmlutils"):
        read_sbml(sbml, promote=False, validate=False)
    assert caplog.text.count(message) == 1
    assert message not in capsys.readouterr().out


def test_validate_doc_twice_gives_equal_results() -> None:
    """Validating leaves the error log of the document as it was."""
    sbml = _SBML_TEMPLATE.format(model_id="1m", attributes=' foo="1"')
    doc = read_sbml(sbml, promote=False, validate=False)
    n_log = doc.getNumErrors()
    options = ValidationOptions(log_errors=False)
    first = _error_ids(validate_doc(doc, options))
    second = _error_ids(validate_doc(doc, options))
    assert first == second
    assert doc.getNumErrors() == n_log


def test_validate_sbml_reports_malformed_xml() -> None:
    """Validation reports a source which cannot be read, it does not raise."""
    result = validate_sbml("<sbml garbage", ValidationOptions(log_errors=False))
    assert result.error_count > 0
    assert not result.is_valid()


def test_validate_sbml_raises_for_a_path_which_does_not_exist(tmp_path: Path) -> None:
    """A path which does not exist is not a document which can be reported on."""
    with pytest.raises(FileNotFoundError, match=r"does_not_exist\.xml"):
        validate_sbml(tmp_path / "does_not_exist.xml")


def test_sbml_error_info_severity_predicates() -> None:
    """The snapshot answers the severity questions like the libsbml error."""
    from sbmlutils.validation import SBMLErrorInfo

    for severity in (
        libsbml.LIBSBML_SEV_NOT_APPLICABLE,
        libsbml.LIBSBML_SEV_INFO,
        libsbml.LIBSBML_SEV_WARNING,
        libsbml.LIBSBML_SEV_ERROR,
        libsbml.LIBSBML_SEV_FATAL,
    ):
        err = libsbml.SBMLError(10101, 3, 2, "msg", 0, 0, severity, 0)
        info = SBMLErrorInfo.from_error(err)
        assert info.isInfo() == err.isInfo()
        assert info.isWarning() == err.isWarning()
        assert info.isError() == err.isError()
        assert info.isFatal() == err.isFatal()


def test_validate_doc_prints_one_line_for_a_perfect_model(
    caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    """A model without findings is reported in one printed line, nothing logged."""
    doc = libsbml.SBMLDocument(3, 2)
    doc.createModel()
    with caplog.at_level(logging.DEBUG, logger="sbmlutils.validation"):
        result = validate_doc(doc)
    assert result.is_perfect()
    lines = capsys.readouterr().out.strip().splitlines()
    assert len(lines) == 1
    assert lines[0].startswith("Partial Rust screening ")
    assert caplog.records == []


#: a comp model which is valid, but whose flat model sets the parameter `p`
#: with an assignment rule and the rate rule of the submodel parameter it
#: replaces, which only the check of the flat model reports; it declares no
#: units, so it is checked without the units
_SBML_COMP_INVALID_FLAT_MODEL = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<sbml xmlns="http://www.sbml.org/sbml/level3/version2/core" '
    'xmlns:comp="http://www.sbml.org/sbml/level3/version1/comp/version1" '
    'level="3" version="2" comp:required="true">'
    '<model id="top"><listOfParameters><parameter id="p" constant="false">'
    "<comp:listOfReplacedElements>"
    '<comp:replacedElement comp:submodelRef="sub" comp:idRef="k"/>'
    "</comp:listOfReplacedElements></parameter></listOfParameters>"
    '<listOfRules><assignmentRule variable="p">'
    '<math xmlns="http://www.w3.org/1998/Math/MathML"><cn>1</cn></math>'
    "</assignmentRule></listOfRules>"
    '<comp:listOfSubmodels><comp:submodel comp:id="sub" comp:modelRef="md"/>'
    "</comp:listOfSubmodels></model>"
    '<comp:listOfModelDefinitions><comp:modelDefinition id="md">'
    '<listOfParameters><parameter id="k" constant="false"/></listOfParameters>'
    '<listOfRules><rateRule variable="k">'
    '<math xmlns="http://www.w3.org/1998/Math/MathML"><cn>2</cn></math>'
    "</rateRule></listOfRules>"
    "</comp:modelDefinition></comp:listOfModelDefinitions></sbml>"
)


def test_validate_doc_checks_the_flat_model_of_a_comp_document() -> None:
    """The flat model of a comp document is checked by default."""
    doc: libsbml.SBMLDocument = libsbml.readSBMLFromString(
        _SBML_COMP_INVALID_FLAT_MODEL
    )

    result = validate_doc(
        doc, ValidationOptions(log_errors=False, units_consistency=False)
    )

    assert {error.getErrorId() for error in result.errors} == {
        libsbml.CompFlatModelNotValid,
        libsbml.MultipleAssignmentOrRateRules,
    }


def test_validate_doc_without_the_flat_model_of_a_comp_document() -> None:
    """`comp_flat_model=False` skips the check of the flat model."""
    doc: libsbml.SBMLDocument = libsbml.readSBMLFromString(
        _SBML_COMP_INVALID_FLAT_MODEL
    )

    result = validate_doc(
        doc,
        ValidationOptions(
            log_errors=False, units_consistency=False, comp_flat_model=False
        ),
    )

    assert result.errors == []
    # the option holds for the validation only, the document is left as it was
    assert not doc.getPlugin("comp").getOverrideCompFlattening()
    result = validate_doc(
        doc, ValidationOptions(log_errors=False, units_consistency=False)
    )
    assert result.error_count == 2


def test_validate_doc_without_the_flat_model_of_a_core_document() -> None:
    """`comp_flat_model=False` is accepted for a document without comp."""
    result = validate_doc(
        read_sbml(BASIC_SBML),
        ValidationOptions(log_errors=False, comp_flat_model=False),
    )

    assert result.is_valid()


def _repeated_finding_doc(n: int) -> libsbml.SBMLDocument:
    """Create a document with `n` parameters which all lack a unit."""
    doc = libsbml.SBMLDocument(3, 2)
    model = doc.createModel()
    model.setId("m")
    for k in range(n):
        parameter = model.createParameter()
        parameter.setId(f"p{k}")
        parameter.setValue(1.0)
        parameter.setConstant(True)
    return doc


def test_repeated_findings_are_printed_up_to_a_limit(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A finding repeated on every element is printed a few times and summarized.

    The result keeps every finding; the output names the rest in one line, and
    the report ends with the table of the findings by error id.
    """
    doc = _repeated_finding_doc(30)
    result = validate_doc(doc, ValidationOptions(max_findings_per_error=3))
    out = capsys.readouterr().out

    groups = result.groups()
    assert sum(g.count for g in groups) == result.all_count
    group = next(g for g in groups if g.count == 30)
    assert out.count(f"{group.severity_string} {group.error_id} ") == 3
    assert f"27 further finding(s) {group.error_id}" in out
    # the header of the table, whose box characters differ between platforms
    assert re.search(r"severity\W+id\W+package\W+count\W+message", out), out


def test_all_findings_are_printed_without_a_limit(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """`max_findings_per_error=None` prints every finding one by one."""
    doc = _repeated_finding_doc(12)
    result = validate_doc(doc, ValidationOptions(max_findings_per_error=None))
    out = capsys.readouterr().out
    group = next(g for g in result.groups() if g.count == 12)
    assert out.count(f"{group.severity_string} {group.error_id} ") == 12
    assert "further finding(s)" not in out


def test_validation_prints_and_does_not_log(
    caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    """The report and the findings are output: printed, nothing is logged."""
    doc = _repeated_finding_doc(2)
    with caplog.at_level(logging.DEBUG, logger="sbmlutils"):
        validate_doc(doc)
    assert "Partial Rust screening" in capsys.readouterr().out
    assert caplog.records == []


def test_findings_with_brackets_are_printed_as_they_are() -> None:
    """A message is text, not markup: square brackets survive the printing."""
    finding = SBMLErrorInfo(
        error_id=1,
        severity=libsbml.LIBSBML_SEV_ERROR,
        severity_string="Error",
        category=0,
        category_string="General",
        line=3,
        column=0,
        message="detail [x] and [/red] stay",
        short_message="short [bold]",
        package="",
    )
    console = Console(record=True, width=200)
    console.print(finding_text(finding, index=0))
    text = console.export_text()
    assert "short [bold]" in text
    assert "detail [x] and [/red] stay" in text


def test_error_message_is_plain_text_with_the_error_id() -> None:
    """A logged finding names its error id and carries no rich markup."""
    doc = _repeated_finding_doc(1)
    result = validate_doc(doc, ValidationOptions(log_errors=False))
    finding = [*result.errors, *result.warnings][0]
    message, severity = error_string(finding, index=0)
    assert message.startswith(f"E0 [{finding.getSeverityAsString()}] ")
    assert f" {finding.getErrorId()} " in message
    assert "[/" not in message
    assert severity == finding.getSeverity()


def test_validation_result_renders_as_rich_table() -> None:
    """`console.print(result)` gives the findings grouped by error id."""
    doc = _repeated_finding_doc(5)
    result = validate_doc(doc, ValidationOptions(log_errors=False))
    console = Console(record=True, width=200)
    console.print(result)
    text = console.export_text()
    assert f"{result.warning_count} warning(s)" in text
    for group in result.groups():
        assert str(group.error_id) in text
    assert repr(result).startswith("ValidationResult(errors=")


def test_validate_sbml_names_the_file_in_the_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The report of a validated file names its path, not the document object."""
    path = tmp_path / "model.xml"
    path.write_text(DEMO_SBML.read_text(encoding="utf-8"), encoding="utf-8")
    validate_sbml(path, ValidationOptions(log_errors=False))
    out = capsys.readouterr().out
    assert str(path.resolve()) in out
    assert "<SBMLDocument>" not in out
