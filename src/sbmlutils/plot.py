"""Rich reaction diagrams and an optional console browser for validation results."""

from __future__ import annotations

import re
from itertools import islice
from pathlib import Path
from xml.etree.ElementTree import Element, ParseError, tostring

from defusedxml.common import DefusedXmlException
from defusedxml.ElementTree import fromstring
from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from sbmlutils._libsbml import available, libsbml
from sbmlutils._native import current_core
from sbmlutils.console import console as package_console
from sbmlutils.console import quiet
from sbmlutils.io import files, validate_sbml
from sbmlutils.native import RustDocument
from sbmlutils.validation import (
    SBMLErrorInfo,
    ValidationOptions,
    ValidationResult,
    finding_text,
    validate_doc,
)

type _Document = str | RustDocument | libsbml.SBMLDocument


# ANSI names let the terminal or HTML export theme supply contrasting colours.
_COMPARTMENT = "bold green"
_SPECIES = "bold cyan"
_PARAMETER = "bold blue"
_REACTION = "bold magenta"
_SID = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*\b")


def _expression(
    formula: str, styles: dict[str, str], local: set[str] | None = None
) -> Text:
    """Style whole identifiers only. Local parameters shadow model symbols."""
    text = Text(formula, style="italic")
    for match in _SID.finditer(formula):
        name = match.group()
        style = _PARAMETER if local and name in local else styles.get(name)
        if style:
            text.stylize(style, *match.span())
    return text


def _formula(parent: Element) -> str:
    """Format the actual MathML, preserving unknown math as an explicit gap."""
    math = parent.find("{http://www.w3.org/1998/Math/MathML}math")
    if math is None:
        return parent.get("formula", "")
    xml = tostring(math, encoding="unicode")
    if (core := current_core()) is not None:
        try:
            return core.mathml_formula(xml)
        except ValueError:
            pass
    if available():
        node = libsbml.readMathMLFromString(xml)
        if node is not None:
            return libsbml.formulaToL3String(node)
    return "?"


def _side(reaction: Element, ns: str, side: str, styles: dict[str, str]) -> Text:
    """Format stoichiometry in the order of the SBML species references."""
    terms = Text()
    for ref in reaction.iterfind(f"{ns}listOf{side}/{ns}speciesReference"):
        if terms:
            terms.append(" + ")
        if (math := ref.find(f"{ns}stoichiometryMath")) is not None:
            terms.append("(").append(_expression(_formula(math) or "?", styles)).append(
                ") "
            )
        elif (value := ref.get("stoichiometry", "1")) not in {"1", "1.0"}:
            terms.append(f"{value} ")
        terms.append(ref.get("species", "?"), style=_SPECIES)
    return terms or Text("∅")


def _count(number: int, name: str) -> str:
    """Format the noun after a count."""
    return (
        f"{number} {name}" if number == 1 or name == "species" else f"{number} {name}s"
    )


def _overview(doc: _Document, limit: int) -> Panel:
    """Show direct Core elements even when a package cannot be decoded."""
    if isinstance(doc, str):
        xml = doc
    elif isinstance(doc, RustDocument):
        xml = doc.xml
    else:
        xml = libsbml.writeSBMLToString(doc)
    try:
        root = fromstring(xml, forbid_dtd=True)
    except (DefusedXmlException, ParseError, ValueError):
        return Panel(Text("Cannot display XML", style="bold red"), title="SBML")
    namespace, _, tag = root.tag.rpartition("}")
    ns = namespace + "}" if namespace else ""
    model = root.find(f"{ns}model") if tag == "sbml" else None
    if model is None:
        return Panel(Text("No model found", style="bold red"), title="SBML")
    title = Text(
        f"SBML L{root.get('level', '?')}V{root.get('version', '?')}", style="bold cyan"
    )
    title.append(
        "   " + (model.get("id") or model.get("name") or "Unnamed model"),
        style="bold magenta",
    )
    grid = Table.grid(padding=(0, 2))
    grid.add_column(style="bold")
    grid.add_column()

    # Restrict traversal to Core lists in the top-level model. Neither foreign
    # package elements nor model definitions count towards these totals.
    def elements(plural: str, *names: str) -> list[Element]:
        container = model.find(f"{ns}listOf{plural}")
        if container is None:
            return []
        tags = {ns + name for name in names}
        return [child for child in container if child.tag in tags]

    compartments = elements("Compartments", "compartment")
    species = elements("Species", "species")
    parameters = elements("Parameters", "parameter")
    reactions = elements("Reactions", "reaction")
    rules = elements("Rules", "assignmentRule", "rateRule", "algebraicRule")
    counts = (
        (len(compartments), "compartment"),
        (len(species), "species"),
        (len(parameters), "parameter"),
        (len(reactions), "reaction"),
        (len(rules), "rule"),
        (len(elements("Events", "event")), "event"),
    )
    grid.add_row(
        "Elements", " · ".join(_count(n, name) for n, name in counts if n) or "None"
    )
    if any(key.endswith("}required") for key in root.attrib):
        grid.add_row("Scope", "Top-level Core only. Package contents omitted.")
    styles = {}
    for items, name, style in (
        (compartments, "Compartments", _COMPARTMENT),
        (species, "Species", _SPECIES),
        (parameters, "Parameters", _PARAMETER),
        (reactions, "Reactions", _REACTION),
    ):
        # Symbols hidden by the row limit can still occur in visible formulas.
        styles.update((sid, style) for item in items if (sid := item.get("id")))
        if not items or items is reactions:
            continue
        labels = Text()
        for item in islice(items, limit):
            if labels:
                labels.append("   ")
            labels.append(item.get("id", "?"), style=style)
            if items is species:
                labels.append(" [").append(
                    item.get("compartment", "?"), style=_COMPARTMENT
                ).append("]")
                if "initialAmount" in item.attrib:
                    labels.append(f" amount={item.get('initialAmount')}")
                elif "initialConcentration" in item.attrib:
                    labels.append(f" conc={item.get('initialConcentration')}")
            elif items is parameters:
                labels.append(f"={item.get('value', '?')}")
                if units := item.get("units"):
                    labels.append(f" {units}")
        if (extra := len(items) - limit) > 0:
            labels.append(f"   … {extra} more")
        grid.add_row(Text(name, style=style), labels)
    for reaction in islice(reactions, limit):
        flow = _side(reaction, ns, "Reactants", styles)
        reversible = reaction.get(
            "reversible", "?" if root.get("level") == "3" else "true"
        )
        arrow = {"true": "⇌", "1": "⇌", "false": "→", "0": "→"}.get(reversible, "?")
        flow.append(f" {arrow} ", style=_REACTION)
        flow.append(_side(reaction, ns, "Products", styles))
        modifiers = reaction.iterfind(
            f"{ns}listOfModifiers/{ns}modifierSpeciesReference"
        )
        for index, modifier in enumerate(modifiers):
            flow.append(", " if index else "   via ")
            flow.append(modifier.get("species", "?"), style=_SPECIES)
        if (law := reaction.find(f"{ns}kineticLaw")) is not None:
            local = {
                sid
                for tag in ("localParameter", "parameter")
                for element in law.iter(ns + tag)
                if (sid := element.get("id"))
            }
            flow.append("   ").append(_expression(_formula(law) or "?", styles, local))
        grid.add_row(Text(reaction.get("id", "Reaction"), style=_REACTION), flow)
    if (extra := len(reactions) - limit) > 0:
        grid.add_row("", f"… {_count(extra, 'more reaction')}")
    for rule in islice(rules, limit):
        target = rule.get("variable", "0" if rule.tag == ns + "algebraicRule" else "?")
        expression = Text(target, style=styles.get(target, ""))
        if rule.tag == ns + "rateRule":
            expression = Text("d(").append(expression).append(")/dt")
        expression.append(" = ").append(_expression(_formula(rule) or "?", styles))
        grid.add_row("Rule", expression)
    if (extra := len(rules) - limit) > 0:
        grid.add_row("", f"… {_count(extra, 'more rule')}")
    return Panel(grid, title=title, title_align="left", border_style="cyan")


def _finding(result: ValidationResult, index: int) -> SBMLErrorInfo:
    """Index errors followed by warnings without copying large result lists."""
    if index < result.error_count:
        return result.errors[index]
    return result.warnings[index - result.error_count]


def _severity(label: str, *, error: bool) -> Text:
    """Use shape and text as well as colour to distinguish findings."""
    return (
        Text(f"× {label}", "bold red") if error else Text(f"▲ {label}", "bold yellow")
    )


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
        message = error.message.strip().rsplit("\n", 1)[-1].strip()
        if not message or len(message) > 140:
            message = error.short_message or message
        table.add_row(
            str(index + 1),
            _severity(error.severity_string, error=index < result.error_count),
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
    doc: _Document,
    validation_options: ValidationOptions | None = None,
    *,
    filepath: Path | None = None,
    max_bytes: int | None = None,
    allow_external_models: bool = True,
    console: Console | None = None,
    interactive: bool = False,
    limit: int = 8,
) -> ValidationResult:
    """Plot the top-level reaction network and validate the document.

    Args:
        doc: SBML XML text, an open Rust snapshot or a libSBML document.
        filepath: Intended location of XML or a snapshot for relative comp sources.
            A libSBML document supplies its own location.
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
        if isinstance(doc, (str, RustDocument)):
            if isinstance(doc, str) and not files.is_xml_source(doc):
                raise ValueError("Expected SBML XML text, not a path")
            result = validate_sbml(
                doc,
                validation_options=validation_options,
                filepath=filepath,
                max_bytes=max_bytes,
                allow_external_models=allow_external_models,
            )
        else:
            result = validate_doc(
                doc,
                validation_options=validation_options,
                max_bytes=max_bytes,
                allow_external_models=allow_external_models,
            )
    _render_plot(doc, result, console, limit, interactive)
    return result


def _render_plot(
    doc: _Document,
    result: ValidationResult,
    console: Console,
    limit: int = 8,
    interactive: bool = False,
) -> None:
    """Render a snapshot at the console width without repeating validation."""
    console.print(_overview(doc, limit))
    label = result._partial_label
    if result.complete:
        label = "Rust validation" if result.backend == "rust" else "libSBML validation"
    status = Text(label, style="bold")
    for name, count in (
        ("error", result.error_count),
        ("warning", result.warning_count),
    ):
        status.append("\n" if name == "error" and console.width < 54 else "   ")
        label = _count(count, name)
        status.append(_severity(label, error=name == "error") if count else label)
    console.print(status)
    if result.all_count:
        _inspect(result, console, limit, interactive)
