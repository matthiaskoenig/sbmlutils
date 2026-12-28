"""Read Level 2 and 3 documents and edit and validate Level 3 with Rust."""

from __future__ import annotations

from collections.abc import Callable, Generator, Iterable, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import (
    TYPE_CHECKING,
    Any,
    Literal,
    NotRequired,
    Protocol,
    TypedDict,
    runtime_checkable,
)

from sbmlutils._native import Session, _core, active
from sbmlutils.io import files

if TYPE_CHECKING:
    from sbmlutils.validation import ValidationOptions


__all__ = [
    "DocumentSource",
    "RustDocument",
    "RustFinding",
    "RustValidationReport",
    "build_document",
    "decode_document",
    "edit_document",
    "edit_sbml",
    "flatten_document",
    "flatten_sbml_rust",
    "inspect_document",
    "inspect_sbml",
    "merge_documents",
    "open_document",
    "use_python",
    "use_rust",
    "validate_document",
    "validate_sbml_rust",
]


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
    complete: bool
    findings: list[RustFinding]
    skipped: list[str]
    truncated: bool
    hierarchy: NotRequired[FlattenedModel | MissingSource | FlatteningFailure]


@runtime_checkable
class RustDocument(Protocol):
    """Immutable Rust snapshot. Each edit returns an independent snapshot."""

    @property
    def xml(self) -> str:
        """Return the original XML or the XML produced by the last edit."""
        ...

    def decode(self) -> dict[str, Any]:
        """Materialize an editable definition, including supported packages."""
        ...

    def decode_factory(
        self, *, constructors: dict[str, Callable[..., Any]] | None = None
    ) -> dict[str, Any]:
        """Project the tree for sbml_to_model, including editable formulas."""
        ...

    def edit(self, edits: list[dict[str, Any]]) -> RustDocument:
        """Apply source-preserving edits to the top-level model."""
        ...

    def flatten(self, *, sources: dict[str, str] | None = None) -> str:
        """Flatten using only explicitly supplied source documents."""
        ...

    def validate(
        self,
        *,
        sources: dict[str, str] | None = None,
        options: dict[str, bool] | None = None,
    ) -> RustValidationReport:
        """Validate without reparsing, using the specification profile by default."""
        ...


type DocumentSource = Path | str | RustDocument


def _snapshot(source: RustDocument) -> RustDocument:
    if not isinstance(source, RustDocument):
        raise TypeError("Expected a path, an XML string or an open Rust document")
    return source


def _split_source(source: DocumentSource) -> tuple[Path | str, RustDocument | None]:
    """Preserve file locations and pass an existing tree alongside its XML."""
    if isinstance(source, Path | str):
        return source, None
    return _snapshot(source).xml, source


@contextmanager
def use_python() -> Generator[None]:
    """Disable automatic Rust dispatch in this context, including nested calls."""
    token = active.set(None)
    try:
        yield
    finally:
        active.reset(token)


@contextmanager
def use_rust(*, allow_fallback: bool = True) -> Generator[Session]:
    """Require a Rust provider and track eligible parser and factory calls.

    The returned session records native reads, writes and fallback reasons.
    Exiting the context restores the previous backend, even if an operation
    raised. Set `allow_fallback=False` to raise ValueError when a read, write
    or validation would fall back to libSBML. Explicit reference checks
    remain available.
    """
    session = Session(_core(), allow_fallback=allow_fallback)
    token = active.set(session)
    try:
        yield session
    finally:
        active.reset(token)


def _xml(source: DocumentSource) -> str:
    if not isinstance(source, Path | str):
        return _snapshot(source).xml
    if isinstance(source, str) and files.is_xml_source(source):
        return source
    return files.read_text(Path(source), max_bytes=64 * 1024 * 1024)


def inspect_document(
    source: DocumentSource, *, summary: bool = False
) -> dict[str, Any]:
    """Read model fields or counts without resolving any external models."""
    core = _core()
    return (core.summary if summary else core.inspect)(_xml(source))


def decode_document(source: DocumentSource) -> dict[str, Any]:
    """Decode a portable definition including supported packages and metadata.

    Use this dictionary with build_document. Unlike sbml_to_model this operation
    does not create Python factory objects or fall back on unsupported input.
    """
    if not isinstance(source, Path | str):
        return _snapshot(source).decode()
    return _core().decode_document(_xml(source))


def _checked_xml(
    output: str | RustDocument,
    validate: bool,
    options: ValidationOptions | None,
    operation: str,
) -> str:
    """Check generated XML without allowing external model resolution."""
    if validate:
        from sbmlutils.io import validate_sbml
        from sbmlutils.validation import SBMLValidationError

        result = validate_sbml(output, options, allow_external_models=False)
        if not result.is_valid():
            raise SBMLValidationError(result, f"{operation} SBML failed validation")
    return output if isinstance(output, str) else output.xml


def build_document(
    definition: Mapping[str, Any],
    *,
    validate: bool = True,
    validation_options: ValidationOptions | None = None,
) -> str:
    """Build portable SBML and check the result with the selected validator.

    External models are never loaded from in-memory definitions. For a hierarchy
    with external dependencies, validate the files in their intended location.
    """
    core = _core()
    data = definition if isinstance(definition, dict) else dict(definition)
    output = (
        core.Document.from_model(data)
        if validate and hasattr(core, "Document")
        else core.build(data)
    )
    return _checked_xml(output, validate, validation_options, "Generated")


def edit_document(
    source: DocumentSource,
    edits: list[dict[str, Any]],
    *,
    validate: bool = True,
    validation_options: ValidationOptions | None = None,
) -> str:
    """Apply one batch of edits to Level 3 XML and return the resulting text.

    The input is never overwritten. Rust checks supported Core documents.
    External model resolution is disabled for this in-memory operation.
    """
    output = (
        _core().edit(_xml(source), edits)
        if isinstance(source, Path | str)
        else _snapshot(source).edit(edits)
    )
    return _checked_xml(output, validate, validation_options, "Edited")


def open_document(source: DocumentSource) -> RustDocument:
    """Open an immutable SBML snapshot.

    The shared sbmlsim-core bindings support Level 2 for XML access and
    inspection. Level 3 supports repeated validation, edits and decoding.

    The snapshot owns the input. Editing it never changes the original file.
    External dependencies must be supplied explicitly to validate or flatten.
    """
    if not isinstance(source, Path | str):
        return _snapshot(source)
    document = getattr(_core(), "Document", None)
    if document is None:
        raise ImportError("Install a Rust provider with the shared Document API")
    return document(_xml(source))


def merge_documents(
    sources: Iterable[Mapping[str, Any] | DocumentSource],
    *,
    validate: bool = True,
    validation_options: ValidationOptions | None = None,
) -> str:
    """Combine plain Level 3 Core definitions into one SBML XML string.

    Pass native build dictionaries, XML strings, open documents or paths.
    Rust appends element lists in input order and takes model fields from the
    final definition. A repeated unit id keeps its first position and its last
    definition. Other duplicate ids are validation errors.

    Inputs must agree on SBML version and formula grammar. Package content and
    document extensions cannot be combined. Use Model.merge_definitions for
    Python factory objects and merge_sbml_files for hierarchical composition.

    Only the combined document is validated, so one input can refer to an
    object defined by another. No external models are resolved.
    """
    if isinstance(sources, (str, bytes, Path, Mapping)):
        raise TypeError("Pass an iterable of definitions or document sources.")
    core = _core()
    definitions: list[dict[str, Any]] = []
    for source in sources:
        if isinstance(source, Mapping):
            definitions.append(dict(source))
        elif isinstance(source, (Path, str, RustDocument)):
            definitions.append(core.decode(_xml(source)))
        else:
            raise TypeError("Expected a definition, XML string, path or open document.")
    xml: str = core.merge(definitions)
    return _checked_xml(xml, validate, validation_options, "Merged")


def _dependencies(
    xml: str, sources: Mapping[str, DocumentSource] | None
) -> dict[str, str] | None:
    """Read only explicitly provided inputs within the shared comp budget."""
    if sources is None:
        return None
    from sbmlutils._native.sources import SourceBudget

    budget = SourceBudget(xml)
    return {
        key: budget.read(key, _split_source(value)[0]) for key, value in sources.items()
    }


def validate_document(
    source: DocumentSource,
    *,
    sources: Mapping[str, DocumentSource] | None = None,
    validation_options: ValidationOptions | None = None,
) -> RustValidationReport:
    """Screen Level 3 Core XML with optional explicit comp dependencies.

    Map source names to XML strings, open documents or trusted paths. Nested
    names are relative to the referring document. XML references never trigger
    file or URL access.

    The default includes the additional Level 3 specification checks.
    For full reference checks use validate_sbml with backend="libsbml".
    Malformed XML and unsupported inputs raise ValueError.
    The Rust implementation is shared by the simulation and utilities wheels.
    """
    from sbmlutils._native.validation import validate_xml

    if validation_options is not None and not validation_options._rust_enabled():
        raise ValueError("validate_document requires the Rust backend")
    xml = _xml(source)
    prepared = None if isinstance(source, Path | str) else source
    return validate_xml(
        _core(),
        xml,
        sources=_dependencies(xml, sources),
        options=validation_options,
        prepared=prepared,
    )


def flatten_document(
    source: DocumentSource, *, sources: Mapping[str, DocumentSource] | None = None
) -> str:
    """Return flattened Core XML without validating it or writing a file.

    Pass external models explicitly by relative name. As for validate_document,
    each supplied value may be an XML string, trusted path or open document.
    The references in the model never cause file or network access.
    """
    xml = _xml(source)
    documents = _dependencies(xml, sources)
    if not isinstance(source, Path | str):
        return source.flatten(sources=documents)
    return flatten_sbml_rust(xml, sources=documents)


def flatten_sbml_rust(xml: str, *, sources: Mapping[str, str] | None = None) -> str:
    """Flatten XML in memory. Use flatten_document for files and snapshots.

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


# Keep existing imports and call signatures without a second implementation.
inspect_sbml = inspect_document
edit_sbml = edit_document
validate_sbml_rust = validate_document
