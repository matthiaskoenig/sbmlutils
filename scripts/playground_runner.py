"""Execute one scratchpad cell in Pyodide and return data for the overview page."""

import linecache
from collections.abc import Iterable
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass
from io import StringIO
from typing import Any

from defusedxml.ElementTree import fromstring
from rich.console import Console
from rich.terminal_theme import TerminalTheme

import sbmlutils.factory as factory
from sbmlutils.console import quiet
from sbmlutils.factory import Model, Units
from sbmlutils.factory._lookup import SIdList, _Alias
from sbmlutils.io import validate_sbml
from sbmlutils.native import RustDocument, open_document
from sbmlutils.plot import _render_plot
from sbmlutils.validation import ValidationOptions, ValidationResult

LIGHT = TerminalTheme(
    (255, 255, 255),
    (29, 32, 36),
    [
        (29, 32, 36),
        (178, 41, 23),
        (20, 106, 65),
        (133, 88, 0),
        (33, 79, 165),
        (134, 50, 148),
        (0, 100, 119),
        (255, 255, 255),
    ],
)
DARK = TerminalTheme(
    (27, 30, 33),
    (236, 238, 240),
    [
        (27, 30, 33),
        (255, 128, 111),
        (116, 220, 165),
        (250, 195, 93),
        (135, 185, 255),
        (229, 149, 244),
        (95, 212, 227),
        (236, 238, 240),
    ],
)

CHECKS = {
    "internal_consistency",
    "general_consistency",
    "identifier_consistency",
    "mathml_consistency",
    "units_consistency",
    "sbo_consistency",
    "overdetermined_model",
    "modeling_practice",
    "comp_flat_model",
    "specification_checks",
}


def _validate(doc: RustDocument, disabled: Iterable[str]) -> ValidationResult:
    """Check the same portable snapshot with the selected Rust options."""
    options = ValidationOptions(log_errors=False)
    for key in disabled:
        if key not in CHECKS:
            raise ValueError(f"Unknown validation check: {key}")
        setattr(options, key, False)
    with quiet():
        return validate_sbml(
            doc, validation_options=options, allow_external_models=False
        )


def _upload(xml: str) -> RustDocument:
    """Keep uploaded XML separate from Python code and require a standalone model."""
    root = fromstring(xml, forbid_dtd=True)
    if root.tag.split("}")[-1] != "sbml":
        raise ValueError("This XML file has no SBML root element.")
    if any(node.tag.endswith("}externalModelDefinition") for node in root.iter()):
        raise ValueError("External comp models cannot be opened in the scratchpad.")
    if not any(node.tag.split("}")[-1] == "model" for node in root):
        raise ValueError("The uploaded SBML document has no model.")
    if root.get("level") in {"1", "2"}:
        try:
            import libsbml
        except ModuleNotFoundError as error:
            raise LegacyConversionRequired(
                "Convert a copy to Level 3 first."
            ) from error
        from sbmlutils.io import read_sbml

        doc = read_sbml(xml, allow_external_models=False, max_bytes=5 * 1024**2)
        if not doc.setLevelAndVersion(3, 2, strict=True):
            raise ValueError(
                "Level 3 conversion failed. " + doc.getErrorLog().toString()
            )
        print(
            "Converted a copy to SBML Level 3 Version 2. Compare with the original before use."
        )
        xml = libsbml.writeSBMLToString(doc)
    return open_document(xml)


class LegacyConversionRequired(ValueError):
    """The user can choose to load the separate Level 1/2 converter."""


def _symbols(model: Model | RustDocument) -> dict[str, list[str]]:
    """Offer the public factory and current SIds without evaluating editor text."""
    names = {"": [*factory.__all__, "model", "print"]}
    if not isinstance(model, Model):
        names["model"] = ["xml", "decode", "edit", "flatten", "validate"]
        return names
    names["Units"] = [key for key in dir(Units) if not key.startswith("_")]
    names["model"] = [key for key in dir(model) if not key.startswith("_")]
    names["model[]"] = model._ipython_key_completions_()
    for key, group in vars(model).items():
        if isinstance(group, SIdList):
            names["model." + key] = group._ipython_key_completions_()
    for key, field in vars(Model).items():
        if isinstance(field, _Alias):
            names["model." + key] = names.get("model." + field.field.name, [])
    return names


@dataclass
class Snapshot:
    """Validated document held by the worker until the next run."""

    document: RustDocument
    result: ValidationResult
    messages: str
    symbols: dict[str, list[str]]

    def revalidate(self, disabled: Iterable[str]) -> None:
        """Check the same document without executing the cell again."""
        self.result = _validate(self.document, disabled)

    def report(self, dark: bool, width: int) -> str:
        """Reflow the diagram on resize without executing user code again."""
        console = Console(
            file=StringIO(), record=True, force_jupyter=False, width=width
        )
        _render_plot(self.document, self.result, console)
        return console.export_html(
            inline_styles=True,
            code_format="{code}",
            theme=DARK if dark else LIGHT,
        )

    def output(self, dark: bool = False, width: int = 76) -> dict[str, Any]:
        """Collect the three output tabs for one completed execution."""
        result = self.result
        return {
            "sbml": self.document.xml,
            "backend": result.backend,
            "report": self.report(dark, width),
            "messages": self.messages,
            "symbols": self.symbols,
            "errors": result.error_count,
            "warnings": result.warning_count,
            "skipped": list(result.skipped_checks),
            "findings": [
                f"{item.severity_string} {item.error_id} · line {item.line}\n{item.message.strip()}"
                for item in (*result.errors, *result.warnings)
            ],
        }


def run_cell(
    code: str, xml: str | None = None, disabled: Iterable[str] = ()
) -> Snapshot:
    """Run explicitly supplied Python in a new namespace and validate its SBML."""
    namespace: dict[str, Any] = {"__name__": "__scratchpad__"}
    output = StringIO()
    with redirect_stdout(output), redirect_stderr(output):
        if xml is not None:
            namespace["uploaded"] = _upload(xml)
        # Tracebacks need the actual source for the in-memory filename.
        linecache.cache["<scratchpad>"] = (
            len(code),
            None,
            code.splitlines(keepends=True),
            "<scratchpad>",
        )
        exec(compile(code, "<scratchpad>", "exec"), namespace)  # noqa: S102
        model = namespace.get("model")
        if isinstance(model, Model):
            doc = open_document(model.get_sbml(sbml_version=2))
        elif isinstance(model, RustDocument):
            doc = model
        else:
            raise TypeError("Assign a factory Model or a Rust document to 'model'.")
        result = _validate(doc, disabled)
    return Snapshot(doc, result, output.getvalue(), _symbols(model))
