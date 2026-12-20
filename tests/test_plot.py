"""Rich model diagrams and terminal inspection of validation results."""

from io import StringIO
from pathlib import Path
from unittest.mock import patch

import libsbml
import pytest
from rich.console import Console

from sbmlutils.console import quiet
from sbmlutils.factory import (
    Compartment,
    ExternalModelDefinition,
    Model,
    Parameter,
    RateRule,
    Reaction,
    Species,
    Submodel,
)
from sbmlutils.plot import plot_model
from sbmlutils.validation import ValidationOptions


def test_plot_snapshot(capsys: pytest.CaptureFixture[str]) -> None:
    """The diagram uses current elements, stoichiometry, kinetics and rules."""
    model = Model("demo")
    cell = model.add(Compartment("cell", 1))
    model.add(
        Species("A", cell, initialAmount=2),
        Reaction("loss", "2 A ->", formula="k*A"),
        Parameter("k", 1, constant=False),
        RateRule("k", "A"),
    )
    out = StringIO()
    console = Console(file=out, width=100, record=True)
    with patch.object(console, "input", side_effect=AssertionError):
        result = model.plot(ValidationOptions.reference(), console=console)
    text = out.getvalue()
    assert "A [cell] amount=2" in text
    assert "k=1" in text
    assert "2 A → ∅" in text
    assert "k * A" in text
    assert "d(k)/dt = A" in text
    assert "libSBML validation" in text
    assert result.backend == "libsbml"
    assert "k * A" in console.export_html()
    assert not capsys.readouterr().out
    model.reactions.clear()
    model.plot()
    assert "2 A → ∅" not in capsys.readouterr().out


def test_plot_interactive() -> None:
    """Browse pages and open an individual warning after the errors."""
    doc = libsbml.SBMLDocument(3, 2)
    model = doc.createModel()
    model.setId("example")
    parameter = model.createParameter()
    parameter.setId("p")
    parameter.setConstant(True)
    out = StringIO()
    console = Console(file=out, width=100)
    result = plot_model(doc, console=console, limit=1)
    assert result.errors
    assert result.warnings
    assert "more findings" in out.getvalue()
    assert "Partial Rust screening" in out.getvalue()
    out.seek(0)
    out.truncate()
    commands = ["0", "n", "p", str(result.error_count + 1), "q"]
    with patch.object(console, "input", side_effect=commands) as prompt:
        plot_model(doc, interactive=True, console=console, limit=1)
    assert prompt.call_count == len(commands)
    text = out.getvalue()
    assert "Choose a finding number" in text
    assert str(result.errors[1].error_id) in text
    assert f"Warning {result.warnings[0].error_id}" in text
    assert result.warnings[0].message.strip() in text
    with patch.object(console, "input", side_effect=EOFError):
        plot_model(doc, console=console, interactive=True)


def test_plot_quiet(capsys: pytest.CaptureFixture[str]) -> None:
    """Never prompt in quiet mode or when there are no findings."""
    with patch("builtins.input", side_effect=AssertionError):
        with quiet():
            result = Model("demo", objects=[Parameter("k", 1)]).plot(interactive=True)
        assert not capsys.readouterr().out
        assert result.all_count
        assert Model("empty").plot(interactive=True).is_perfect()
    with pytest.raises(ValueError, match="limit"):
        Model("demo").plot(limit=0)


def test_plot_comp(tmp_path: Path) -> None:
    """Resolve external definitions only when requested for untrusted input."""
    child = tmp_path / "child.xml"
    child.write_text(Model("child").get_sbml(), encoding="utf-8")
    parent = Model(
        "parent",
        objects=[
            ExternalModelDefinition("part", child.name, "child"),
            Submodel("instance", "part"),
        ],
    )
    path = tmp_path / "parent.xml"
    assert parent.plot(filepath=path).is_valid()
    with pytest.raises(ValueError, match="External comp"):
        parent.plot(filepath=path, allow_external_models=False)
    assert not path.exists()


def test_plot_invalid_upload() -> None:
    """A missing model retains its original reader findings."""
    doc = libsbml.readSBMLFromString("<sbml>")
    out = StringIO()
    result = plot_model(
        doc, console=Console(file=out, width=90), allow_external_models=False
    )
    assert result.error_count
    assert "No model found" in out.getvalue()
    assert str(result.errors[0].error_id) in out.getvalue()
