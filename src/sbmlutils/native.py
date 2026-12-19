"""Opt-in Rust backend for the regular factory and parser, plus batch XML edits."""

from collections.abc import Generator, Mapping
from contextlib import contextmanager
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Any, Literal, NotRequired, TypedDict

from sbmlutils._native import Session, active
from sbmlutils.io import files
from sbmlutils.io.sbml import validate_sbml
from sbmlutils.validation import SBMLValidationError, ValidationOptions


def _core(*, extended: bool = False) -> ModuleType:
    bundled = getattr(import_module("sbmlsim_core"), "sbml", None)
    if (
        isinstance(bundled, ModuleType)
        and getattr(bundled, "CONTRACT", None) == "sbmlutils/1"
        and (not extended or hasattr(bundled, "decode_document"))
    ):
        return bundled
    try:
        core = import_module("sbmlutils_core")
    except ModuleNotFoundError as e:
        if e.name != "sbmlutils_core":
            raise
        raise ImportError(
            "Install sbmlutils-core or a build of sbmlsim-core with sbmlutils/1"
        ) from e
    if getattr(core, "CONTRACT", None) != "sbmlutils/1":
        raise ImportError("The installed sbmlutils-core must support sbmlutils/1")
    if extended and not hasattr(core, "decode_document"):
        raise ImportError("Document operations require sbmlutils-core 0.2 or newer")
    return core


@contextmanager
def use_rust() -> Generator[Session]:
    """Route supported calls to sbml_to_model and create_model through Rust.

    The returned session records native reads, writes and fallback reasons.
    Validation uses libSBML, including for files written by Rust. Exiting the
    context restores the previous backend, even if an operation raised.
    """
    session = Session(_core())
    token = active.set(session)
    try:
        yield session
    finally:
        active.reset(token)


def _xml(source: Path | str) -> str:
    if isinstance(source, str) and files.is_xml_source(source):
        return source
    return files.read_text(Path(source), max_bytes=64 * 1024 * 1024)


def inspect_sbml(source: Path | str, *, summary: bool = False) -> dict[str, Any]:
    """Read model fields or counts without resolving any external models."""
    core = _core()
    return (core.summary if summary else core.inspect)(_xml(source))


def decode_document(source: Path | str) -> dict[str, Any]:
    """Decode a portable definition including supported packages and metadata.

    Use this dictionary with build_document. Unlike sbml_to_model this operation
    does not create Python factory objects or fall back on unsupported input.
    """
    return _core(extended=True).decode_document(_xml(source))


def build_document(
    definition: dict[str, Any],
    *,
    validate: bool = True,
    validation_options: ValidationOptions | None = None,
) -> str:
    """Build portable SBML and by default check the result with libSBML.

    External models are never loaded from in-memory definitions. For a hierarchy
    with external dependencies, validate the files in their intended location.
    """
    xml: str = _core(extended=True).build(definition)
    if validate:
        result = validate_sbml(
            xml, validation_options=validation_options, allow_external_models=False
        )
        if not result.is_valid():
            raise SBMLValidationError(result, "Generated SBML failed validation")
    return xml


def edit_sbml(
    source: Path | str,
    edits: list[dict[str, Any]],
    *,
    validate: bool = True,
    validation_options: ValidationOptions | None = None,
) -> str:
    """Apply one batch of edits to Level 3 XML and return the resulting text.

    The input is never overwritten. Full libSBML validation is on by default.
    External model resolution is disabled for this in-memory operation.
    """
    xml: str = _core().edit(_xml(source), edits)
    if validate:
        result = validate_sbml(
            xml, validation_options=validation_options, allow_external_models=False
        )
        if not result.is_valid():
            raise SBMLValidationError(result, "Edited SBML failed validation")
    return xml


class RustFinding(TypedDict):
    """A Core diagnostic with one-based source coordinates and a libSBML rule ID."""

    code: int
    severity: Literal["error", "warning"]
    line: int
    column: int
    element: str
    id: str | None
    message: str


class FlattenedModel(TypedDict):
    """Diagnostics for the generated XML, with its own source coordinates."""

    status: Literal["flattened"]
    report: "RustValidationReport"


class MissingSource(TypedDict):
    """The first unresolved reference, relative to the main document."""

    status: Literal["unresolved"]
    source: str


class FlatteningFailure(TypedDict):
    """The hierarchy could not be instantiated."""

    status: Literal["failed"]
    message: str


class RustValidationReport(TypedDict):
    """A partial screening report. An empty list cannot certify validity."""

    profile: Literal["sbml-core/1"]
    complete: Literal[False]
    findings: list[RustFinding]
    skipped: list[str]
    truncated: bool
    hierarchy: NotRequired[FlattenedModel | MissingSource | FlatteningFailure]


def validate_sbml_rust(
    source: Path | str, *, sources: Mapping[str, str | Path] | None = None
) -> RustValidationReport:
    """Screen Level 3 Core XML with optional explicit comp dependencies.

    Map source names to XML strings or trusted paths. Nested names are relative
    to the referring document. XML references never trigger file or URL access.

    Use this for feedback while editing. Run sbmlutils.io.validate_sbml on the
    final artifact. Malformed XML and unsupported inputs raise ValueError.
    The Rust implementation is shared by the simulation and utilities wheels.
    """
    xml = _xml(source)
    simulation = import_module("sbmlsim_core")
    validate = getattr(simulation, "validate_sbml", None)
    if validate is None:
        validate = getattr(_core(), "validate", None)
    if validate is None:
        raise ImportError("Rebuild the Rust wheel with validation support")
    report: RustValidationReport
    if sources is None:
        report = validate(xml)
    else:
        report = validate(
            xml, sources={name: _xml(doc) for name, doc in sources.items()}
        )
    if report["profile"] != "sbml-core/1" or report["complete"] is not False:
        raise ValueError("Unexpected Rust validation contract")
    return report
