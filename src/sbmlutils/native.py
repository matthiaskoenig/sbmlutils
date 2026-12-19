"""Rust backend for the regular factory and parser, plus batch XML edits."""

from __future__ import annotations

from collections.abc import Generator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, NotRequired, TypedDict

from sbmlutils._native import Session, _core, active
from sbmlutils._native.merge import merge_documents as merge_documents
from sbmlutils.io import files

if TYPE_CHECKING:
    from sbmlutils.validation import ValidationOptions


@contextmanager
def use_python() -> Generator[None]:
    """Disable automatic Rust dispatch in this context, including nested calls."""
    token = active.set(None)
    try:
        yield
    finally:
        active.reset(token)


@contextmanager
def use_rust() -> Generator[Session]:
    """Require a Rust provider and track eligible parser and factory calls.

    The returned session records native reads, writes and fallback reasons.
    Exiting the context restores the previous backend, even if an operation
    raised. Use ValidationOptions to request libSBML validation.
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
    return _core().decode_document(_xml(source))


def _checked_xml(
    xml: str, validate: bool, options: ValidationOptions | None, operation: str
) -> str:
    """Check generated XML without allowing external model resolution."""
    if validate:
        from sbmlutils.io.sbml import validate_sbml
        from sbmlutils.validation import SBMLValidationError

        result = validate_sbml(xml, options, allow_external_models=False)
        if not result.is_valid():
            raise SBMLValidationError(result, f"{operation} SBML failed validation")
    return xml


def build_document(
    definition: dict[str, Any],
    *,
    validate: bool = True,
    validation_options: ValidationOptions | None = None,
) -> str:
    """Build portable SBML and check the result with the selected validator.

    External models are never loaded from in-memory definitions. For a hierarchy
    with external dependencies, validate the files in their intended location.
    """
    xml: str = _core().build(definition)
    return _checked_xml(xml, validate, validation_options, "Generated")


def edit_sbml(
    source: Path | str,
    edits: list[dict[str, Any]],
    *,
    validate: bool = True,
    validation_options: ValidationOptions | None = None,
) -> str:
    """Apply one batch of edits to Level 3 XML and return the resulting text.

    The input is never overwritten. Rust checks supported Core documents.
    External model resolution is disabled for this in-memory operation.
    """
    xml: str = _core().edit(_xml(source), edits)
    return _checked_xml(xml, validate, validation_options, "Edited")


class RustFinding(TypedDict):
    """A Core diagnostic with one-based source coordinates and a libSBML rule ID."""

    code: int
    package: NotRequired[str]
    severity: Literal["error", "warning"]
    line: int
    column: int
    element: str
    id: str | None
    message: str


class FlattenedModel(TypedDict):
    """Diagnostics for the generated XML, with its own source coordinates."""

    status: Literal["flattened"]
    report: RustValidationReport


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

    profile: Literal["sbml-core/1", "sbml-specification/1"]
    complete: Literal[False]
    findings: list[RustFinding]
    skipped: list[str]
    truncated: bool
    hierarchy: NotRequired[FlattenedModel | MissingSource | FlatteningFailure]


def validate_sbml_rust(
    source: Path | str,
    *,
    sources: Mapping[str, str | Path] | None = None,
    validation_options: ValidationOptions | None = None,
) -> RustValidationReport:
    """Screen Level 3 Core XML with optional explicit comp dependencies.

    Map source names to XML strings or trusted paths. Nested names are relative
    to the referring document. XML references never trigger file or URL access.

    Use ValidationOptions.specification() for additional Level 3 checks.
    For full reference checks use validate_sbml with backend="libsbml".
    Malformed XML and unsupported inputs raise ValueError.
    The Rust implementation is shared by the simulation and utilities wheels.
    """
    from sbmlutils._native.validation import validate_xml

    if validation_options is not None and not validation_options._rust_enabled():
        raise ValueError("validate_sbml_rust requires the Rust backend")
    documents = (
        {name: _xml(doc) for name, doc in sources.items()}
        if sources is not None
        else None
    )
    return validate_xml(
        _core(), _xml(source), sources=documents, options=validation_options
    )


def flatten_sbml_rust(xml: str, *, sources: Mapping[str, str] | None = None) -> str:
    """Flatten Level 3 comp XML to Core XML in memory, removing all ports.

    Supply external documents as XML strings keyed by source name. Nested
    relative names resolve against the referring document's location in
    the mapping. A reference never causes file or network access.

    This operation does not validate the model. Use factory.comp.flatten_sbml
    for the libSBML file workflow, or flatten_sbml_doc for in-place conversion.

    Raises:
        ImportError: The installed Rust provider lacks bounded flattening.
        ValueError: Invalid XML, unresolved references, or a flattening limit.
    """
    flatten = getattr(_core(), "flatten", None)
    if flatten is None:
        raise ImportError(
            "Install a newer sbmlutils-core or sbmlsim-core with bounded flattening."
        )
    return flatten(xml, sources=dict(sources) if sources is not None else None)
