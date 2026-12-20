"""Rich reaction diagrams and an optional console browser for validation results."""

from __future__ import annotations

from itertools import islice

import libsbml
from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from sbmlutils.console import console as package_console
from sbmlutils.console import quiet
from sbmlutils.validation import (
    SBMLErrorInfo,
    ValidationOptions,
    ValidationResult,
    finding_text,
    validate_doc,
)


def _side(references: libsbml.ListOfSpeciesReferences) -> str:
    """Format stoichiometry in the order of the SBML species references."""
    terms = []
    for ref in references:
        coefficient = ""
        if ref.isSetStoichiometryMath():
            math = ref.getStoichiometryMath().getMath()
            coefficient = f"({libsbml.formulaToL3String(math)}) " if math else "? "
        elif ref.isSetStoichiometry() and ref.getStoichiometry() != 1:
            coefficient = f"{ref.getStoichiometry():g} "
        terms.append(coefficient + (ref.getSpecies() or "?"))
    return " + ".join(terms) or "∅"


def _count(number: int, name: str) -> str:
    """Format the noun after a count."""
    return (
        f"{number} {name}" if number == 1 or name == "species" else f"{number} {name}s"
    )


def _overview(doc: libsbml.SBMLDocument, limit: int) -> Panel:
    """Show direct model elements and the fluxes connecting species."""
    model = doc.getModel()
    title = Text(f"SBML L{doc.getLevel()}V{doc.getVersion()}", style="bold cyan")
    if model is None:
        return Panel(Text("No model found", style="bold red"), title="SBML")
    title.append("   " + (model.getId() or model.getName() or "Unnamed model"))
    grid = Table.grid(padding=(0, 2))
    grid.add_column(style="bold cyan")
    grid.add_column()
    counts = (
        (model.getNumCompartments(), "compartment"),
        (model.getNumSpecies(), "species"),
        (model.getNumParameters(), "parameter"),
        (model.getNumReactions(), "reaction"),
        (model.getNumRules(), "rule"),
        (model.getNumEvents(), "event"),
    )
    grid.add_row(
        "Elements", " · ".join(_count(n, name) for n, name in counts if n) or "None"
    )
    if model.getNumSpecies():
        species = []
        for element in islice(model.getListOfSpecies(), limit):
            label = f"{element.getId()} [{element.getCompartment() or '?'}]"
            if element.isSetInitialAmount():
                label += f" amount={element.getInitialAmount():g}"
            elif element.isSetInitialConcentration():
                label += f" conc={element.getInitialConcentration():g}"
            species.append(label)
        if (extra := model.getNumSpecies() - limit) > 0:
            species.append(f"… {extra} more")
        grid.add_row("Species", Text("   ".join(species)))
    if model.getNumParameters():
        parameters = []
        for parameter in islice(model.getListOfParameters(), limit):
            value = f"{parameter.getValue():g}" if parameter.isSetValue() else "?"
            label = f"{parameter.getId()}={value}"
            if parameter.isSetUnits():
                label += f" {parameter.getUnits()}"
            parameters.append(label)
        if (extra := model.getNumParameters() - limit) > 0:
            parameters.append(f"… {extra} more")
        grid.add_row("Parameters", Text("   ".join(parameters)))
    for reaction in islice(model.getListOfReactions(), limit):
        flow = Text(_side(reaction.getListOfReactants()))
        flow.append(" ⇌ " if reaction.getReversible() else " → ", style="bold cyan")
        flow.append(_side(reaction.getListOfProducts()))
        if reaction.getNumModifiers():
            modifiers = ", ".join(m.getSpecies() for m in reaction.getListOfModifiers())
            flow.append(f"   via {modifiers}", style="magenta")
        law = reaction.getKineticLaw()
        if law is not None and law.isSetMath():
            flow.append(
                "   " + libsbml.formulaToL3String(law.getMath()), style="italic"
            )
        grid.add_row(Text(reaction.getId() or "Reaction"), flow)
    if (extra := model.getNumReactions() - limit) > 0:
        grid.add_row("", f"… {_count(extra, 'more reaction')}")
    for rule in islice(model.getListOfRules(), limit):
        target = rule.getVariable() or "0"
        if rule.isRate():
            target = f"d({target})/dt"
        expression = (
            libsbml.formulaToL3String(rule.getMath()) if rule.isSetMath() else "?"
        )
        grid.add_row("Rule", Text(f"{target} = {expression}"))
    if (extra := model.getNumRules() - limit) > 0:
        grid.add_row("", f"… {_count(extra, 'more rule')}")
    return Panel(grid, title=title, title_align="left", border_style="cyan")


def _finding(result: ValidationResult, index: int) -> SBMLErrorInfo:
    """Index errors followed by warnings without copying large result lists."""
    if index < result.error_count:
        return result.errors[index]
    return result.warnings[index - result.error_count]


def _findings(result: ValidationResult, start: int, limit: int) -> Table:
    """Page the findings in a stable order, errors first."""
    table = Table(box=box.SIMPLE, show_edge=False, pad_edge=False, expand=True)
    table.add_column("#", justify="right")
    table.add_column("Severity")
    table.add_column("Rule")
    table.add_column("Line")
    table.add_column("Finding", ratio=1)
    for index in range(start, min(start + limit, result.all_count)):
        error = _finding(result, index)
        style = "bold red" if index < result.error_count else "yellow"
        message = error.message.strip().rsplit("\n", 1)[-1].strip()
        if not message or len(message) > 140:
            message = error.short_message or message
        table.add_row(
            str(index + 1),
            Text(error.severity_string, style),
            str(error.error_id),
            str(error.line) if error.line else "·",
            Text(message),
        )
    return table


def _inspect(
    result: ValidationResult, console: Console, limit: int, interactive: bool
) -> None:
    """Display a first page in all environments and prompt only by request."""
    start = 0
    prompt = Text(
        f"Finding 1-{result.all_count} · n next · p previous · q quit > ", style="bold"
    )
    while True:
        console.print(_findings(result, start, limit))
        if not interactive or console.quiet:
            if result.all_count > limit:
                console.print(
                    f"… {_count(result.all_count - limit, 'more finding')}. Use result.show() for details."
                )
            return
        while True:
            try:
                choice = console.input(prompt).strip().lower()
            except (EOFError, KeyboardInterrupt):
                return
            if choice in {"q", ""}:
                return
            if choice == "n" and start + limit < result.all_count:
                start += limit
                break
            if choice == "p" and start:
                start = max(start - limit, 0)
                break
            if (
                choice.isdecimal()
                and len(choice) <= len(str(result.all_count))
                and 1 <= (number := int(choice)) <= result.all_count
            ):
                console.print(finding_text(_finding(result, number - 1)))
            else:
                console.print(
                    "Choose a finding number or an available page.", style="yellow"
                )


def plot_model(
    doc: libsbml.SBMLDocument,
    validation_options: ValidationOptions | None = None,
    *,
    max_bytes: int | None = None,
    allow_external_models: bool = True,
    console: Console | None = None,
    interactive: bool = False,
    limit: int = 8,
) -> ValidationResult:
    """Plot the top-level reaction network and validate the document.

    Args:
        doc: The libSBML document, including its location for relative comp sources.
        validation_options: Backend and consistency checks for validation.
        max_bytes: Decompressed external dependency limit in Rust.
        allow_external_models: Set to False to reject external comp sources.
        console: Rich output destination, by default the package console.
        interactive: Prompt for finding numbers and page navigation.
        limit: Maximum rows per element type and findings per page.

    Returns:
        All findings, including any beyond the displayed page.
    """
    if limit < 1:
        raise ValueError("limit must be positive")
    if console is None:
        console = package_console
    with quiet():
        result = validate_doc(
            doc,
            validation_options=validation_options,
            max_bytes=max_bytes,
            allow_external_models=allow_external_models,
        )
    _render_plot(doc, result, console, limit, interactive)
    return result


def _render_plot(
    doc: libsbml.SBMLDocument,
    result: ValidationResult,
    console: Console,
    limit: int = 8,
    interactive: bool = False,
) -> None:
    """Render a snapshot at the console width without repeating validation."""
    console.print(_overview(doc, limit))
    label = "libSBML validation" if result.complete else result._partial_label
    status = Text(label, style="bold")
    status.append(
        ("\n" if console.width < 48 else "   ") + _count(result.error_count, "error"),
        style="bold red" if result.errors else "green",
    )
    status.append(
        "   " + _count(result.warning_count, "warning"),
        style="yellow" if result.warnings else "green",
    )
    console.print(status)
    if result.all_count:
        _inspect(result, console, limit, interactive)
