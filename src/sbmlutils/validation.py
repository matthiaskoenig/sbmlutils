"""Helpers for validation and checking of SBML and libsbml operations."""

from __future__ import annotations

import logging
import re
import time
from collections import Counter
from collections.abc import Callable, Generator, Iterable
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Literal
from urllib.parse import quote

from rich.console import Console, Group
from rich.markup import escape
from rich.padding import Padding
from rich.style import Style
from rich.table import Table
from rich.text import Text

from sbmlutils._libsbml import libsbml
from sbmlutils.console import console as package_console

if TYPE_CHECKING:
    from sbmlutils.native import RustValidationReport


logger = logging.getLogger(__name__)

# SBMLErrorInfo exposes libSBML's numeric severity codes even when only
# the Rust engine is installed. Keep these wire values independent of SWIG.
_SEV_INFO = 0
_SEV_WARNING = 1
_SEV_ERROR = 2
_SEV_FATAL = 3
_SEV_NOT_APPLICABLE = 6


# `K` is the key a loss is grouped under, constrained rather than unbounded so
# that the groups of a scope can be sorted for a deterministic report; `V` is
# what is collected for one key, e.g. a count with an example
class ScopedLossCollector[K: (str, tuple[str, ...]), V]:
    """Collect the losses of one document and report them once per group.

    Writing a document can lose the same thing over and over: an annotation
    resource of a collection which cannot be canonicalized, an attribute the
    level and version of the document does not have. Reporting each of them
    on its own buries the one decision which fixes all of them under
    thousands of lines. Inside a scope every loss is collected under a key
    and the detail is logged at debug by the caller; when the outermost scope
    ends, one report per key is emitted, in the order of the keys. Outside a
    scope there is nothing to report at the end, so the caller reports the
    loss directly.

    The collection is held in a `ContextVar` rather than in a module global:
    it belongs to the code which writes one document, and a thread starts
    with a fresh context in which the variable holds its default, so writing
    one document does not collect into the report of another.

    The type variable `K` is the key the losses are grouped under, a string
    or a tuple of them, and `V` is what is collected for one key.
    """

    def __init__(self, name: str, report: Callable[[K, V], None]) -> None:
        """Construct a collector.

        Args:
            name: the name of the `ContextVar`, which is used for debugging
                only and should name the package and the kind of loss
            report: called once per key when the outermost scope ends, in the
                order of the keys
        """
        self._groups: ContextVar[dict[K, V] | None] = ContextVar(name, default=None)
        self._report = report

    @contextmanager
    def scope(self) -> Generator[None]:
        """Collect the losses recorded inside and report them when it ends.

        A scope inside an active one collects into it and reports nothing of
        its own, so that a document which is created and then annotated from
        a file is still reported once.

        Yields:
            None
        """
        if self._groups.get() is not None:
            # an inner scope reuses the collection, only the outermost reports
            yield
            return

        groups: dict[K, V] = {}
        token = self._groups.set(groups)
        try:
            yield
        finally:
            self._groups.reset(token)
            # a group which fails to report must neither hide the remaining
            # groups nor replace the exception of the body
            for key in sorted(groups):
                try:
                    self._report(key, groups[key])
                except Exception:
                    logger.exception("Failed to report the losses of '%s'.", key)

    def group(self, key: K, create: Callable[[], V]) -> V | None:
        """Get the group of a key inside a scope, `None` outside one.

        Args:
            key: the key the loss is grouped under
            create: builds the group when the key is seen for the first time

        Returns:
            the group to record the loss in, `None` if no scope is active and
            the caller has to report the loss itself
        """
        groups = self._groups.get()
        if groups is None:
            return None
        group = groups.get(key)
        if group is None:
            group = create()
            groups[key] = group
        return group


@dataclass(frozen=True)
class ConstructionDiagnostic:
    """One grouped construction finding, without references to native objects."""

    code: str
    severity: Literal["info", "warning", "error"]
    message: str
    count: int = 1
    example: str | None = None


class ConstructionError(ValueError):
    """Strict construction rejected reported losses or undeclared targets."""

    def __init__(self, diagnostics: tuple[ConstructionDiagnostic, ...]) -> None:
        """Retain an immutable snapshot of all construction findings."""
        self.diagnostics = diagnostics
        super().__init__(
            "Strict construction failed: "
            + "; ".join(
                f"{d.message} (count={d.count}, example={d.example!r})"
                for d in diagnostics
                if d.severity != "info"
            )
        )


class PreservationError(ValueError):
    """A parse or write would discard reported source content."""

    def __init__(self, diagnostics: tuple[ConstructionDiagnostic, ...]) -> None:
        """Retain an immutable snapshot of the known preservation losses."""
        self.diagnostics = diagnostics
        super().__init__(
            "Round-trip preservation failed: "
            + "; ".join(
                f"{d.message} (count={d.count}, example={d.example!r})"
                for d in diagnostics
            )
        )


@dataclass
class _ConstructionScope:
    strict: bool
    groups: dict[tuple[str, str], ConstructionDiagnostic]

    @property
    def diagnostics(self) -> tuple[ConstructionDiagnostic, ...]:
        return tuple(self.groups.values())


_construction_scope: ContextVar[_ConstructionScope | None] = ContextVar(
    "sbmlutils_construction_scope", default=None
)


@contextmanager
def collect_construction_diagnostics(
    *, strict: bool = False
) -> Generator[_ConstructionScope]:
    """Collect grouped findings in an isolated context, including nested calls.

    The yielded scope exposes a ``diagnostics`` snapshot. Strictness controls
    implicit parameter creation; callers decide when to raise ConstructionError.
    """
    scope = _ConstructionScope(strict=strict, groups={})
    token = _construction_scope.set(scope)
    try:
        yield scope
    finally:
        _construction_scope.reset(token)


def record_construction_diagnostic(
    code: str,
    message: str,
    *,
    severity: Literal["info", "warning", "error"] = "warning",
    example: str | None = None,
    count: int = 1,
) -> None:
    """Record a finding if collection is active, grouping by code and cause."""
    scope = _construction_scope.get()
    if scope is None:
        return
    key = (code, message)
    previous = scope.groups.get(key)
    if previous is None:
        scope.groups[key] = ConstructionDiagnostic(
            code, severity, message, count, example
        )
    else:
        scope.groups[key] = replace(previous, count=previous.count + count)


def allow_implicit_parameter(symbol: str, element: str) -> bool:
    """Record an undeclared assignment target and apply the authoring policy."""
    scope = _construction_scope.get()
    strict = scope is not None and scope.strict
    record_construction_diagnostic(
        "implicit_parameter",
        f"{element} targets an undeclared symbol; declare its parameter explicitly.",
        severity="error" if strict else "warning",
        example=symbol,
    )
    return not strict


def check(value: int | None, message: str) -> bool:
    """Check the libsbml return value and log an error if something happened.

    Args:
        value: the return value of a libsbml call. `None` means libsbml returned
            a null value and is logged as an error. An integer is a libsbml
            return status code: `LIBSBML_OPERATION_SUCCESS` is fine, any other
            code is logged with the text libsbml has for it.
        message: what was attempted, used to construct the error message

    Returns:
        True if the call succeeded, False if an error was logged. The function
        neither raises nor exits, the caller decides what a failure means.
    """
    valid = True
    if value is None:
        logger.error("Error: LibSBML returned a null value trying to <%s>.", message)
        valid = False
    elif isinstance(value, int) and value != libsbml.LIBSBML_OPERATION_SUCCESS:
        logger.error("Error encountered trying to '%s'.", message)
        logger.error(
            "LibSBML returned error code %s: %s",
            value,
            libsbml.OperationReturnValue_toString(value).strip(),
        )
        valid = False

    if not valid:
        record_construction_diagnostic(
            "libsbml_operation_failed",
            f"libSBML operation failed (status {value}).",
            severity="error",
            example=message,
        )
    return valid


@dataclass
class ValidationOptions:
    """Configure Rust validation or the libSBML reference checks.

    * `backend`: The default `rust` checks Level 3 Core and supported packages.
    The Rust profile is partial. Inspect `result.complete` or request
    `libsbml` for reference validation. `auto` is an alias for the default.
    Reference checks require the optional `sbmlutils[libsbml]` extra.
    Unsupported inputs and older wheels without configurable checks use that
    extra when the requested checks cannot run in Rust. Without it, those
    requests raise `ImportError`.

    * `rust_packages`: Allow the Rust package checks in supported namespaces.
    File-based comp models resolve local dependencies relative to each file.

    * `specification_checks`: Include additional Level 3 rules, including
    checks that the reference implementation skips. Set this to False
    to compare the shared checks with libSBML.

    * `general_consistency`: Check SBML language constructs (2xxxx).
    * `identifier_consistency`: Check identifiers and references (103xx).
    * `units_consistency`: Check units of quantities and formulas (105xx).
    * `mathml_consistency`: Check MathML syntax (102xx).
    * `sbo_consistency`: Check SBO terms and their placement (107xx).
    * `overdetermined_model`: Check for overdetermined equations (10601).
    * `modeling_practice`: Report libSBML modeling recommendations.

    * `internal_consistency`: Additional checks that model is consistent XML.

    * `comp_flat_model`: Flatten a comp document and check the flat model as
    well, as libsbml's validation of the comp package does by default. A
    flat model which is not valid is reported as `CompFlatModelNotValid`
    followed by its errors. Turn it off when the flat model is validated
    separately, e.g. after `flatten_sbml`; it has no effect on a document
    without comp.

    * `log_errors`: print every finding on the console of the package, see
    `sbmlutils.console`; the name is kept from the time the report was
    logged. The report itself is printed either way.

    * `max_findings_per_error`: how many findings with the same error id are
    printed one by one, `None` prints all of them. A large model easily
    repeats one finding thousands of times, e.g. a unit warning on every
    reaction; the remaining ones are summarized in one line. The
    `ValidationResult` always holds every finding.
    """

    log_errors: bool = True
    max_findings_per_error: int | None = 10
    internal_consistency: bool = True

    general_consistency: bool = True
    identifier_consistency: bool = True
    mathml_consistency: bool = True
    units_consistency: bool = True
    sbo_consistency: bool = True
    overdetermined_model: bool = True
    modeling_practice: bool = True
    comp_flat_model: bool = True
    backend: Literal["auto", "libsbml", "rust"] = "rust"
    rust_packages: bool = True
    specification_checks: bool = True

    def for_final_output(self) -> ValidationOptions:
        """Select libSBML explicitly while keeping the requested consistency categories."""
        return replace(self, backend="libsbml", specification_checks=False)

    def _categories(self) -> tuple[tuple[str, str, bool], ...]:
        """Keep dispatch, libSBML configuration and the printed report in sync."""
        return (
            (
                "general",
                "LIBSBML_CAT_GENERAL_CONSISTENCY",
                self.general_consistency,
            ),
            (
                "identifier",
                "LIBSBML_CAT_IDENTIFIER_CONSISTENCY",
                self.identifier_consistency,
            ),
            ("mathml", "LIBSBML_CAT_MATHML_CONSISTENCY", self.mathml_consistency),
            (
                "overdetermined",
                "LIBSBML_CAT_OVERDETERMINED_MODEL",
                self.overdetermined_model,
            ),
            ("sbo", "LIBSBML_CAT_SBO_CONSISTENCY", self.sbo_consistency),
            ("units", "LIBSBML_CAT_UNITS_CONSISTENCY", self.units_consistency),
            (
                "modeling practice",
                "LIBSBML_CAT_MODELING_PRACTICE",
                self.modeling_practice,
            ),
        )

    def _rust_enabled(self) -> bool:
        """Validate backend selection before attempting native dispatch."""
        if self.backend not in ("auto", "libsbml", "rust"):
            raise ValueError(f"Unknown validation backend: {self.backend}")
        return self.backend != "libsbml"

    def _rust_options(self) -> dict[str, bool]:
        """Pass only overrides so a default check still works with older bindings."""
        checks = (
            "internal_consistency",
            "general_consistency",
            "identifier_consistency",
            "mathml_consistency",
            "units_consistency",
            "sbo_consistency",
            "overdetermined_model",
            "modeling_practice",
            "comp_flat_model",
        )
        settings = {key: False for key in checks if not getattr(self, key)}
        if self.specification_checks:
            settings["specification"] = True
        return settings

    @classmethod
    def specification(cls, *, log_errors: bool = True) -> ValidationOptions:
        """Check additional Level 3 specification rules and supported packages.

        Inspect the backend and report for unsupported or skipped checks.
        This profile can report findings beyond libSBML's consistency passes.
        """
        return cls(log_errors=log_errors, rust_packages=True, specification_checks=True)

    @classmethod
    def reference(cls, *, log_errors: bool = True) -> ValidationOptions:
        """Run all libSBML consistency categories, including strict units."""
        return cls(log_errors=log_errors, backend="libsbml", specification_checks=False)

    @classmethod
    def full(cls, *, log_errors: bool = True) -> ValidationOptions:
        """Enable all categories and supported package checks.

        This preset still prefers Rust and can produce a partial report.
        Choose `reference()` to require libSBML.
        """
        return cls(log_errors=log_errors, rust_packages=True)

    @classmethod
    def fast(cls, *, log_errors: bool = True) -> ValidationOptions:
        """Check structure and identifiers without expensive unit analysis.

        Select backend="libsbml" for comprehensive validation before sharing
        or simulating a model. This preset leaves all other checks enabled.
        """
        return cls(units_consistency=False, log_errors=log_errors)


@dataclass(frozen=True)
class SBMLErrorInfo:
    """Immutable snapshot of a libsbml `SBMLError`.

    A libsbml error belongs to the error log of its document and is gone with
    the document, so a `ValidationResult` which holds the libsbml objects
    returns garbage once the validated document is freed. The snapshot holds
    plain values and offers the getters of `libsbml.SBMLError` which are used
    on results, so code written against the libsbml object keeps working.
    """

    error_id: int
    severity: int
    severity_string: str
    category: int
    category_string: str
    line: int
    column: int
    message: str
    short_message: str
    package: str

    @staticmethod
    def from_error(error: libsbml.SBMLError) -> SBMLErrorInfo:
        """Take a snapshot of a libsbml error."""
        return SBMLErrorInfo(
            error_id=error.getErrorId(),
            severity=error.getSeverity(),
            severity_string=error.getSeverityAsString(),
            category=error.getCategory(),
            category_string=error.getCategoryAsString(),
            line=error.getLine(),
            column=error.getColumn(),
            message=error.getMessage(),
            short_message=error.getShortMessage(),
            package=error.getPackage(),
        )

    def getErrorId(self) -> int:
        """Get the error id."""
        return self.error_id

    def getSeverity(self) -> int:
        """Get the severity code."""
        return self.severity

    def getSeverityAsString(self) -> str:
        """Get the severity as string."""
        return self.severity_string

    def getCategory(self) -> int:
        """Get the category code."""
        return self.category

    def getCategoryAsString(self) -> str:
        """Get the category as string."""
        return self.category_string

    def getLine(self) -> int:
        """Get the line."""
        return self.line

    def getColumn(self) -> int:
        """Get the column."""
        return self.column

    def getMessage(self) -> str:
        """Get the message."""
        return self.message

    def getShortMessage(self) -> str:
        """Get the short message."""
        return self.short_message

    def getPackage(self) -> str:
        """Get the package."""
        return self.package

    def isInfo(self) -> bool:
        """Check if the severity is informational (libsbml `isInfo`)."""
        return self.severity in (
            _SEV_INFO,
            _SEV_NOT_APPLICABLE,
        )

    def isWarning(self) -> bool:
        """Check if the severity is warning (libsbml `isWarning`)."""
        return self.severity == _SEV_WARNING

    def isError(self) -> bool:
        """Check if the severity is error or fatal (libsbml `isError`)."""
        return self.severity in (_SEV_ERROR, _SEV_FATAL)

    def isFatal(self) -> bool:
        """Check if the severity is fatal (libsbml `isFatal`)."""
        return self.severity == _SEV_FATAL


@dataclass
class ValidationGroup:
    """The findings of a validation which share one error id.

    Attributes:
        error_id: the libsbml error id
        severity: the libsbml severity code
        severity_string: the severity as string
        package: the SBML package, `core` for SBML core
        category: the category of the finding
        short_message: the short message of the finding
        count: how many findings have the error id
        lines: the line of every finding, 0 if libsbml has none
    """

    error_id: int
    severity: int
    severity_string: str
    package: str
    category: str
    short_message: str
    count: int
    lines: list[int]


#: the log level of a libsbml severity
_LOG_LEVELS: dict[int, int] = {
    _SEV_INFO: logging.INFO,
    _SEV_WARNING: logging.WARNING,
    _SEV_ERROR: logging.ERROR,
    _SEV_FATAL: logging.ERROR,
}

#: the rich style of a libsbml severity, see `sbmlutils.console`
_SEVERITY_STYLES: dict[int, str] = {
    _SEV_INFO: "blue",
    _SEV_WARNING: "orange3",
    _SEV_ERROR: "red",
    _SEV_FATAL: "bold red",
}


class ValidationResult:
    """Results of an SBMLDocument validation.

    The errors and warnings are snapshots, they stay valid when the validated
    document is freed. The backend identifies the engine that ran. `complete`
    requires all applicable libSBML categories. A partial Rust screen or a
    restricted reference check has `complete=False`. Aggregates retain each
    original result in `components` and report the union of checks enabled or
    skipped on any input. A category may therefore appear in both lists.
    """

    def __init__(
        self,
        errors: list[SBMLErrorInfo] | None = None,
        warnings: list[SBMLErrorInfo] | None = None,
    ):
        """Initialize ValidationResult."""
        if errors is None:
            errors = []
        if warnings is None:
            warnings = []

        self.errors = errors
        self.warnings = warnings
        self.rust_report: RustValidationReport | None = None
        self.backend: Literal["rust", "libsbml", "mixed"] = "libsbml"
        self.complete = True
        self.enabled_checks: tuple[str, ...] = ()
        self.skipped_checks: tuple[str, ...] = ()
        self.components: tuple[ValidationResult, ...] = ()

    def _set_coverage(
        self,
        options: ValidationOptions,
        comp: bool,
        report: RustValidationReport | None = None,
    ) -> None:
        """Record the selected categories and any limits of the actual engine."""
        checks = {name: enabled for name, _, enabled in options._categories()}
        checks["internal"] = options.internal_consistency
        if comp:
            checks["comp flat model"] = options.comp_flat_model
        if options.specification_checks and options.backend != "libsbml":
            checks["specification"] = report is not None
        self.enabled_checks = tuple(name for name, enabled in checks.items() if enabled)
        self.skipped_checks = tuple(
            name for name, enabled in checks.items() if not enabled
        )
        if report is not None:
            self.backend = "rust"
            self.rust_report = report
            self.skipped_checks += tuple(report["skipped"])
        self.complete = not self.skipped_checks and (
            report is None or report["complete"]
        )

    @property
    def _partial_label(self) -> str:
        if self.backend == "rust":
            return "Partial Rust screening"
        if self.backend == "mixed":
            return "Partial mixed validation"
        return "Partial libSBML validation"

    @property
    def error_count(self) -> int:
        """Get number of errors."""
        return len(self.errors)

    @property
    def warning_count(self) -> int:
        """Get number of warnings."""
        return len(self.warnings)

    @property
    def all_count(self) -> int:
        """Get number of errors and warnings."""
        return self.error_count + self.warning_count

    @staticmethod
    def from_results(results: Iterable[ValidationResult]) -> ValidationResult:
        """Combine findings and retain the scope and native reports of every run."""
        combined = ValidationResult()
        parts = combined.components = tuple(results)
        if parts:
            combined.backend = parts[0].backend
        for part in parts:
            combined.errors.extend(part.errors)
            combined.warnings.extend(part.warnings)
            combined.complete &= part.complete
            if part.backend != combined.backend:
                combined.backend = "mixed"
        combined.enabled_checks = tuple(
            dict.fromkeys(c for p in parts for c in p.enabled_checks)
        )
        combined.skipped_checks = tuple(
            dict.fromkeys(c for p in parts for c in p.skipped_checks)
        )
        reports = [part.rust_report for part in parts if part.rust_report is not None]
        if len(reports) == 1:
            combined.rust_report = reports[0]
        return combined

    def show(
        self, max_per_error: int | None = None, console: Console | None = None
    ) -> None:
        """Print the errors and warnings, colored by their severity.

        Args:
            max_per_error: how many findings with the same error id are printed
                one by one, `None` prints all of them; the rest of every error
                id is summarized in one line
            console: the console to print on, the console of the package by
                default, see `sbmlutils.console`
        """
        if console is None:
            console = package_console
        shown: Counter[int] = Counter()
        for findings in (self.errors, self.warnings):
            for k, error in enumerate(findings):
                error_id = error.getErrorId()
                shown[error_id] += 1
                if max_per_error is None or shown[error_id] <= max_per_error:
                    console.print(finding_text(error, index=k))

        if max_per_error is None:
            return
        for group in self.groups():
            skipped = group.count - max_per_error
            if skipped > 0:
                console.print(
                    Text.assemble(
                        (
                            f"{skipped} further finding(s) {group.error_id}",
                            _SEVERITY_STYLES.get(group.severity, ""),
                        ),
                        f" ({group.short_message}) are not shown, "
                        "they are in the ValidationResult.",
                    )
                )

    def log(self, max_per_error: int | None = None) -> None:
        """Print the errors and warnings, see `show`.

        The name is kept from the time the findings were logged.

        Args:
            max_per_error: see `show`
        """
        self.show(max_per_error=max_per_error)

    def groups(self) -> list[ValidationGroup]:
        """Group the findings by error id, the most severe and frequent first.

        Returns:
            one group per error id, errors before warnings, then by count
        """
        groups: dict[int, ValidationGroup] = {}
        for error in [*self.errors, *self.warnings]:
            error_id = error.getErrorId()
            group = groups.get(error_id)
            if group is None:
                groups[error_id] = ValidationGroup(
                    error_id=error_id,
                    severity=error.getSeverity(),
                    severity_string=error.getSeverityAsString(),
                    package=error.getPackage() or "core",
                    category=error.getCategoryAsString(),
                    short_message=error.getShortMessage(),
                    count=1,
                    lines=[error.getLine()],
                )
            else:
                group.count += 1
                group.lines.append(error.getLine())
        # ranked by the log level of the severity: libsbml numbers its
        # severities, but not in the order of how severe they are
        return sorted(
            groups.values(),
            key=lambda g: (
                -_LOG_LEVELS.get(g.severity, logging.INFO),
                -g.count,
                g.error_id,
            ),
        )

    def __repr__(self) -> str:
        """Get the counts of the result."""
        return (
            f"ValidationResult(errors={self.error_count}, "
            f"warnings={self.warning_count})"
        )

    def __rich__(self) -> Table:
        """Render the findings grouped by error id as a rich table.

        `console.print(result)` gives an overview of a validation, also of a
        large model which repeats one finding thousands of times.

        Returns:
            the table, see `table`
        """
        return self.table()

    def table(self, title: bool = True) -> Table:
        """Get the findings grouped by error id as a rich table.

        Args:
            title: whether the table is titled with the status and the counts

        Returns:
            the table, with a row per error id, see `groups`
        """
        if self.is_perfect():
            title_text = "[green]valid[/green], no errors or warnings"
        else:
            status = "[green]valid[/green]" if self.is_valid() else "[red]invalid[/red]"
            title_text = (
                f"{status}, {self.error_count} error(s), "
                f"{self.warning_count} warning(s)"
            )
        if not self.complete:
            title_text = f"{self._partial_label}, {self.error_count} error(s), {self.warning_count} warning(s)"
        table = Table(
            title=title_text if title else None, title_justify="left", show_lines=False
        )
        table.add_column("severity", no_wrap=True)
        table.add_column("id", justify="right", no_wrap=True)
        table.add_column("package", no_wrap=True)
        table.add_column("count", justify="right", no_wrap=True)
        table.add_column("message", ratio=3)
        table.add_column("lines", ratio=1)
        for group in self.groups():
            style = _SEVERITY_STYLES.get(group.severity, "")
            lines = sorted({line for line in group.lines if line > 0})
            lines_str = ", ".join(str(line) for line in lines[:5])
            if len(lines) > 5:
                lines_str += ", ..."
            table.add_row(
                f"[{style}]{group.severity_string}[/{style}]"
                if style
                else group.severity_string,
                str(group.error_id),
                group.package,
                str(group.count),
                escape(group.short_message),
                lines_str,
            )
        return table

    def is_valid(self) -> bool:
        """Whether the requested checks found no errors. Check complete for screening."""
        return self.error_count == 0

    def is_perfect(self) -> bool:
        """Get perfect status (perfect model), i.e., no errors and warnings."""
        return self.error_count == 0 and self.warning_count == 0


class SBMLValidationError(ValueError):
    """Validation failed, with the immutable result available to the caller."""

    def __init__(self, result: ValidationResult, message: str):
        """Keep the findings available without requiring another validation."""
        super().__init__(message)
        self.result = result


def log_sbml_errors_for_doc(doc: libsbml.SBMLDocument) -> None:
    """Log the errors of a document, for tracing an operation which failed.

    Reading or flattening a document which has errors is a failure which is
    logged; the findings of a validation are its result and are printed
    instead, see `ValidationResult.show`.
    """
    for k in range(doc.getNumErrors()):
        log_sbml_error(error=doc.getError(k))


def log_sbml_error(
    error: libsbml.SBMLError | SBMLErrorInfo, index: int | None = None
) -> None:
    """Log SBMLError at the level of its severity, see `log_sbml_errors_for_doc`.

    The message is plain text, so that it reads the same on every handler; a
    rich handler colors it by its level.
    """
    msg, severity = error_string(error=error, index=index)
    logger.log(_LOG_LEVELS.get(severity, logging.INFO), "%s", msg)


def error_string(
    error: libsbml.SBMLError | SBMLErrorInfo, index: int | None = None
) -> tuple[str, int]:
    """Get string representation and severity of SBMLError.

    The first line names the finding: its index in the result, the severity,
    the error id, the category, the package and the position in the file.
    The short message and the explanation of the specification follow.

    Returns:
        the message and the libsbml severity code
    """
    package: str = error.getPackage() or "core"
    severity: int = error.getSeverity()
    position = f"line {error.getLine()}"
    if error.getColumn():
        position += f", column {error.getColumn()}"
    prefix = f"E{index} " if index is not None else ""
    short = error.getShortMessage().strip()
    detail = error.getMessage().strip()
    lines = [
        f"{prefix}[{error.getSeverityAsString()}] {error.getErrorId()} "
        f"{error.getCategoryAsString()} ({package}, {position})",
        short,
        detail if detail != short else "",
    ]
    return "\n".join(line for line in lines if line), severity


def finding_text(
    error: libsbml.SBMLError | SBMLErrorInfo, index: int | None = None
) -> Group:
    """Render a finding for the console, colored by its severity.

    The heading names the finding, the short message and the explanation of
    the specification are indented below it. The text is assembled rather
    than parsed as markup, so a message with square brackets is printed as it
    is.

    Args:
        error: the finding
        index: its index in the result, printed in front of it

    Returns:
        the renderable of the finding
    """
    style = _SEVERITY_STYLES.get(error.getSeverity(), "")
    package: str = error.getPackage() or "core"
    position = f"line {error.getLine()}"
    if error.getColumn():
        position += f", column {error.getColumn()}"
    heading = Text()
    if index is not None:
        heading.append(f"E{index} ", style="bold")
    heading.append(
        f"{error.getSeverityAsString()} {error.getErrorId()}", style=f"bold {style}"
    )
    heading.append(f" {error.getCategoryAsString()} ({package}, {position})")
    body = Text()
    if short := error.getShortMessage().strip():
        body.append(short, style=style)
    # libsbml separates the explanation, the reference and the detail by
    # newlines and indents the detail, the indentation is dropped
    lines = (line.strip() for line in error.getMessage().splitlines())
    message = "\n".join(line for line in lines if line)
    if message and message != short:
        body.append(f"\n{message}" if body else message, style="dim")
    return Group(heading, Padding(body, (0, 0, 0, 4)))


def _print_report(
    title: str,
    link: str,
    result: ValidationResult,
    options: ValidationOptions,
    seconds: float,
) -> None:
    """Print the report of a validation on the console of the package.

    A model without findings gets one line. Otherwise a rule opens the
    report, followed by what was validated, its status, the checks which
    were disabled, the findings and, where they repeat an error id, the table
    of the findings grouped by error id.

    Args:
        title: what was validated, e.g. the path of a file
        link: the URI the title links to, used when it is a URI
        result: the result of the validation
        options: the options of the validation
        seconds: how long the checks took
    """
    console = package_console
    location = Text(title, style=Style(link=link) if "://" in link else "")
    if not result.complete:
        console.print(
            Text.assemble(
                (result._partial_label, "bold"),
                " ",
                location,
                f"  {result.error_count} error(s), {result.warning_count} warning(s), {seconds:.3f} s",
            )
        )
        if result.backend == "libsbml" and result.skipped_checks:
            console.print(
                f"disabled checks: {', '.join(result.skipped_checks)}", style="dim"
            )
        if result.is_perfect():
            return
    elif result.is_perfect():
        console.print(
            Text.assemble(
                ("valid", "bold green"), " ", location, (f"  {seconds:.3f} s", "dim")
            )
        )
        return

    else:
        style = "orange3" if result.is_valid() else "red"
        console.rule(Text("Validate SBML", style=f"bold {style}"), style=style)
        console.print(location)
        console.print(
            Text.assemble(
                ("valid" if result.is_valid() else "invalid", f"bold {style}"),
                f": {result.error_count} error(s), {result.warning_count} warning(s), "
                f"checked in {seconds:.3f} s",
            )
        )
    if options.log_errors:
        result.show(max_per_error=options.max_findings_per_error, console=console)
    # the table pays off where the findings are not all printed one by one or
    # repeat an error id, which is what buries the one fix in a large model
    if not options.log_errors or result.all_count > len(result.groups()):
        console.print(result.table(title=False))


_WINDOWS_PATH = re.compile(r"^[A-Za-z]:[\\/]")


def _file_uri(title: str) -> str:
    """Get the file URI of a title which is an absolute path.

    Posix and windows paths are converted, everything else (URLs, the string
    representation of a document, relative paths) is returned unchanged.

    Args:
        title: identifier or path of a validation report

    Returns:
        the file URI for an absolute path, else the title.
    """
    if _WINDOWS_PATH.match(title):
        return "file:///" + quote(title.replace("\\", "/"), safe="/:")
    if title.startswith("/"):
        return "file://" + quote(title, safe="/")
    return title


def validate_doc(
    doc: libsbml.SBMLDocument,
    options: ValidationOptions | None = None,
    title: str | None = None,
    *,
    validation_options: ValidationOptions | None = None,
    max_bytes: int | None = None,
    allow_external_models: bool = True,
) -> ValidationResult:
    """Validate SBMLDocument.

    Rust checks a snapshot of the current document, including supported
    extensions. If the reader reported errors, libSBML retains the original
    diagnostics rather than validating a repaired snapshot. During its checks
    the error log of the document is cleared and restored,
    so an `SBMLError` proxy obtained from `doc.getError()` before the call is
    invalid afterwards; take a new one from the document (or use the snapshots
    of the result).

    :param doc: SBMLDocument to check
    :param title: identifier or path for validation report
    :param max_bytes: optional limit on decompressed external dependency bytes
    :param allow_external_models: allow resolution of local comp references
    :param options: original spelling of `validation_options`, retained for compatibility
    :param validation_options: checks and reporting options, as in `validate_sbml`

    :return: ValidationResult
    """
    if validation_options is not None:
        if options is not None:
            raise TypeError("Pass either options or validation_options, not both")
        options = validation_options
    if options is None:
        options = ValidationOptions()

    if not title:
        title = str(doc)
    title = str(title)
    if max_bytes is not None and max_bytes < 0:
        raise ValueError("max_bytes must be nonnegative")
    if not allow_external_models:
        from sbmlutils.io.sbml import _check_external_models

        _check_external_models(doc, False)

    if options._rust_enabled() and doc.getLevel() == 3 and not doc.getNumErrors():
        from sbmlutils._native import current_core
        from sbmlutils._native.validation import try_validate

        if (core := current_core()) is not None:
            result = try_validate(
                core,
                libsbml.writeSBMLToString(doc),
                options,
                title,
                location=doc.getLocationURI(),
                max_bytes=max_bytes,
                allow_external_models=allow_external_models,
            )
            if result is not None:
                return result

    return _validate_libsbml(doc, options, title)


def _comp_prefix_snapshot(
    doc: libsbml.SBMLDocument,
    plugin: libsbml.CompSBMLDocumentPlugin,
    target: str = "comp",
) -> libsbml.SBMLDocument:
    """Give the libSBML flattener its expected prefix without changing the caller.

    libSBML 5.22 can crash in CompModelPlugin.flattenModel when the main
    document uses an alias. Rename XML names by namespace so attribute values,
    text and unrelated prefixes are preserved.
    """
    from defusedxml.minidom import parseString

    uri = plugin.getURI()
    with parseString(libsbml.writeSBMLToString(doc), forbid_dtd=True) as dom:
        for element in dom.getElementsByTagName("*"):
            if element.getAttribute(f"xmlns:{target}") not in ("", uri):
                raise ValueError("Conflicting comp prefix prevents libSBML flattening")
            if element.namespaceURI == uri:
                dom.renameNode(element, uri, f"{target}:{element.localName}")
            for attribute in list(element.attributes.values()):
                if attribute.namespaceURI == uri:
                    dom.renameNode(attribute, uri, f"{target}:{attribute.localName}")
        root = dom.documentElement
        prefix = plugin.getPrefix()
        if prefix and root.hasAttribute(f"xmlns:{prefix}"):
            root.removeAttribute(f"xmlns:{prefix}")
        root.setAttribute(f"xmlns:{target}", uri)
        xml = dom.toxml(encoding="UTF-8").decode()
    snapshot = libsbml.readSBMLFromString(xml)
    snapshot.setLocationURI(doc.getLocationURI())
    comp = snapshot.getPlugin("comp")
    if comp is None or comp.getPrefix() != target:
        raise ValueError("Could not normalize the comp prefix for libSBML flattening")
    return snapshot


def _validate_libsbml(
    doc: libsbml.SBMLDocument, options: ValidationOptions, title: str
) -> ValidationResult:
    """Run the reference checks once, preserving any read diagnostics."""
    if options.backend != "libsbml":
        from sbmlutils._native import current_session

        if (session := current_session()) is not None:
            session.fallback("validate: requested checks or input unsupported by Rust")
    uri = _file_uri(title)

    # the checks append to the error log of the document, validating leaves the
    # log as it found it: the entries are copied here and restored below (a
    # clone of the document is not an option, it is checked differently)
    results_read = _errors_to_result(doc, 0)
    if (
        options.comp_flat_model
        and (plugin := doc.getPlugin("comp")) is not None
        and plugin.getPrefix() != "comp"
    ):
        doc = _comp_prefix_snapshot(doc, plugin)
    saved_log = libsbml.SBMLErrorLog(doc.getErrorLog())

    saved_validators = doc.getApplicableValidators()
    comp_doc: libsbml.CompSBMLDocumentPlugin | None = doc.getPlugin("comp")
    override_flattening = (
        comp_doc.getOverrideCompFlattening() if comp_doc is not None else None
    )
    current = time.perf_counter()
    try:
        for _, category, enabled in options._categories():
            doc.setConsistencyChecks(getattr(libsbml, category), enabled)
        if comp_doc is not None:
            comp_doc.setOverrideCompFlattening(not options.comp_flat_model)
        results_internal: ValidationResult
        if options.internal_consistency:
            results_internal = _check_consistency(doc, internal_consistency=True)
        else:
            results_internal = ValidationResult()

        results_not_internal = _check_consistency(
            doc, internal_consistency=False, units_consistency=options.units_consistency
        )
    finally:
        doc.setApplicableValidators(saved_validators)
        doc.getErrorLog().clearLog()
        for i in range(saved_log.getNumErrors()):
            doc.getErrorLog().add(saved_log.getError(i))
        if comp_doc is not None:
            comp_doc.setOverrideCompFlattening(override_flattening)

    vresults = results_read
    for stage in (results_internal, results_not_internal):
        vresults.errors.extend(stage.errors)
        vresults.warnings.extend(stage.warnings)
    vresults._set_coverage(options, comp_doc is not None)

    _print_report(
        title=title,
        link=uri,
        result=vresults,
        options=options,
        seconds=time.perf_counter() - current,
    )

    return vresults


def _errors_to_result(doc: libsbml.SBMLDocument, start: int) -> ValidationResult:
    """Split the entries of the error log from `start` on into errors and warnings.

    Args:
        doc: SBMLDocument
        start: index of the first entry to read

    Returns:
        ValidationResult
    """
    errors = []
    warnings = []
    for i in range(start, doc.getNumErrors()):
        error = SBMLErrorInfo.from_error(doc.getError(i))
        severity = error.getSeverity()
        if severity in (_SEV_ERROR, _SEV_FATAL):
            errors.append(error)
        else:
            warnings.append(error)
    return ValidationResult(errors=errors, warnings=warnings)


def _check_consistency(
    doc: libsbml.SBMLDocument,
    internal_consistency: bool = False,
    units_consistency: bool = False,
) -> ValidationResult:
    """Run one consistency check and get the errors it found.

    libsbml appends the findings of a check to the error log of the document,
    which already holds the read errors and the findings of earlier checks.
    Only the entries added by this check are returned, the return value of the
    check (the number of failures) is not an index into the log.

    Args:
        doc: SBMLDocument
        internal_consistency: flag for internal consistency
        units_consistency: check units strictly

    Returns:
        ValidationResult
    """
    n_before = doc.getNumErrors()
    if internal_consistency:
        doc.checkInternalConsistency()
    elif units_consistency:
        doc.checkConsistencyWithStrictUnits()
    else:
        doc.checkConsistency()

    return _errors_to_result(doc, n_before)
