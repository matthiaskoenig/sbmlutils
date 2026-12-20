"""Execute one scratchpad cell in Pyodide and return data for the overview page."""

from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass
from io import StringIO
from typing import Any

import libsbml
from defusedxml.ElementTree import fromstring
from rich.console import Console
from rich.terminal_theme import DEFAULT_TERMINAL_THEME, MONOKAI

from sbmlutils.console import quiet
from sbmlutils.factory import Document, Model
from sbmlutils.io import read_sbml
from sbmlutils.plot import _render_plot
from sbmlutils.validation import ValidationOptions, ValidationResult, validate_doc


def _upload(xml: str) -> libsbml.SBMLDocument:
    """Keep uploaded XML separate from Python code and require a standalone model."""
    root = fromstring(xml, forbid_dtd=True)
    if root.tag.split("}")[-1] != "sbml":
        raise ValueError("This XML file has no SBML root element.")
    doc = read_sbml(xml, allow_external_models=False, max_bytes=5 * 1024**2)
    if doc.getModel() is None:
        raise ValueError("The uploaded SBML document has no model.")
    if doc.getLevel() < 3:
        if not doc.setLevelAndVersion(3, 2, strict=True):
            raise ValueError(
                "Level 3 conversion failed. " + doc.getErrorLog().toString()
            )
        print(
            "Converted a copy to SBML Level 3 Version 2. Compare with the original before use."
        )
    return doc


@dataclass
class Snapshot:
    """Validated document held by the worker until the next run."""

    document: libsbml.SBMLDocument
    result: ValidationResult
    messages: str

    def report(self, dark: bool, width: int) -> str:
        """Reflow the diagram on resize without executing user code again."""
        console = Console(
            file=StringIO(), record=True, force_jupyter=False, width=width
        )
        _render_plot(self.document, self.result, console)
        return console.export_html(
            inline_styles=True,
            code_format="{code}",
            theme=MONOKAI if dark else DEFAULT_TERMINAL_THEME,
        )

    def output(self, dark: bool = False, width: int = 76) -> dict[str, Any]:
        """Collect the three output tabs for one completed execution."""
        result = self.result
        return {
            "sbml": libsbml.writeSBMLToString(self.document),
            "report": self.report(dark, width),
            "messages": self.messages,
            "errors": result.error_count,
            "warnings": result.warning_count,
            "findings": [
                f"{item.severity_string} {item.error_id} · line {item.line}\n{item.message.strip()}"
                for item in (*result.errors, *result.warnings)
            ],
        }


def run_cell(code: str, xml: str | None = None) -> Snapshot:
    """Run explicitly supplied Python in a new namespace and validate its SBML."""
    namespace: dict[str, Any] = {"__name__": "__scratchpad__"}
    output = StringIO()
    with redirect_stdout(output), redirect_stderr(output):
        if xml is not None:
            namespace["uploaded"] = _upload(xml)
        exec(compile(code, "<scratchpad>", "exec"), namespace)  # noqa: S102
        model = namespace.get("model")
        if isinstance(model, Model):
            doc = Document(model=model).create_sbml()
        elif isinstance(model, libsbml.SBMLDocument):
            doc = model
        else:
            raise TypeError(
                "Assign a factory Model or a libSBML SBMLDocument to 'model'."
            )
        with quiet():
            result = validate_doc(
                doc,
                validation_options=ValidationOptions.reference(),
                allow_external_models=False,
            )
    return Snapshot(doc, result, output.getvalue())
