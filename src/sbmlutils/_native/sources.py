"""Supply local comp dependencies to Rust without installing a URI resolver."""

from __future__ import annotations

import os
from collections import deque
from pathlib import Path
from urllib.parse import unquote, urlsplit
from xml.etree.ElementTree import ParseError

from defusedxml.common import DefusedXmlException
from defusedxml.ElementTree import fromstring

from sbmlutils.io import files

_COMP = "{http://www.sbml.org/sbml/level3/version1/comp/version1}"
_DEFINITIONS = f"{_COMP}listOfExternalModelDefinitions/{_COMP}externalModelDefinition"
_MAX_DEPTH = 64  # The same nesting limit as the Rust comp flattener.
_MAX_BYTES = 64 * 1024 * 1024
_MAX_SOURCES = 4096


class SourceBudget:
    """Match the Rust input limits before passing an explicit source map."""

    def __init__(self, xml: str, max_bytes: int | None = None) -> None:
        self._remaining = _MAX_BYTES - len(xml.encode())
        self._limit = _MAX_SOURCES
        self._content = _MAX_BYTES if max_bytes is None else max_bytes

    def read(self, key: str, source: Path | str) -> str:
        """Preserve UTF-8 bytes including BOM and CRLF for comp:md5."""
        self._limit -= 1
        self._remaining -= len(key.encode())
        if self._limit < 0 or self._remaining < 0:
            raise files.InputSizeLimitError(
                "Composition exceeds 4096 sources or 64 MiB"
            )
        limit = min(self._remaining, self._content)
        if isinstance(source, str) and files.is_xml_source(source):
            content = source.encode()
            if len(content) > limit:
                raise files.InputSizeLimitError("Composition exceeds 64 MiB")
        else:
            content = files.read_bytes(Path(source), max_bytes=limit)
        self._remaining -= len(content)
        self._content -= len(content)
        return content.decode("utf-8")


def document_path(location: str) -> Path | None:
    """Distinguish libSBML's literal file:<path> from a quoted file:// URI."""
    if location.startswith("file:") and not location.startswith("file://"):
        return _absolute_local_path(location[5:])
    return _file_uri_path(location)


def _file_uri_path(location: str) -> Path | None:
    """Decode a local absolute file URI, never a remote URL."""
    if not location or not location.lower().startswith("file:"):
        return None
    try:
        uri = urlsplit(location)
    except ValueError:
        return None
    if uri.netloc.lower() not in ("", "localhost") or uri.query or uri.fragment:
        return None
    return _absolute_local_path(unquote(uri.path))


def _absolute_local_path(name: str) -> Path | None:
    """Reject relative paths and UNC shares after decoding."""
    if os.name == "nt" and name.startswith("/") and name[2:3] == ":":
        name = name[1:]
    if name.replace("\\", "/").startswith("//") or "\0" in name:
        return None
    path = Path(name)
    return path if path.is_absolute() else None


def _references(xml: str) -> list[str]:
    """Collect only actual document-level comp references, ignoring notes and comments."""
    if "externalModelDefinition" not in xml:
        return []
    try:
        root = fromstring(xml, forbid_dtd=True)
    except (ParseError, DefusedXmlException, ValueError):
        # The validator reports malformed input. Never dereference it here.
        return []
    if root.tag not in (
        "{http://www.sbml.org/sbml/level3/version1/core}sbml",
        "{http://www.sbml.org/sbml/level3/version2/core}sbml",
    ):
        return []
    return [node.get(f"{_COMP}source", "") for node in root.findall(_DEFINITIONS)]


def _local_file(directory: Path, source: str) -> Path | None:
    """Resolve local URI paths without dereferencing network or UNC locations."""
    if source.lower().startswith("file:"):
        return _file_uri_path(source)
    if not source or source.startswith("//") or "\\" in source:
        return None
    try:
        uri = urlsplit(source)
    except ValueError:
        return None
    if uri.scheme or uri.netloc or uri.query or uri.fragment:
        return None
    name = unquote(uri.path)
    if not name or "\0" in name or name.startswith("//") or "\\" in name:
        return None
    return directory / name


def _source_key(base: str, source: str) -> str:
    """Match the lexical keys of Rust's comp_source_path, independent of OS paths."""
    if source.startswith("/") or "://" in source:
        return source
    parts = [part for part in base.rpartition("/")[0].split("/") if part]
    for part in source.split("/"):
        if part == ".." and parts and parts[-1] != "..":
            parts.pop()
        elif part not in ("", "."):
            parts.append(part)
    return "/".join(parts)


def external_sources(
    xml: str,
    source_path: Path | None,
    *,
    max_bytes: int | None = None,
    allow_external_models: bool = True,
) -> dict[str, str] | None:
    """Read each dependency once into the explicit map expected by Rust.

    Resolve references relative to their declaring file. A string without a
    location has no implicit base directory. Missing and nonlocal sources stay
    absent so Rust reports the unresolved reference against the owning model.
    """
    refs = _references(xml)
    if not refs:
        return None
    if not allow_external_models:
        raise ValueError("External comp model references are disabled")
    if source_path is None:
        return None

    pending = deque([("", source_path.absolute().parent, refs, 0)])
    documents: dict[str, str] = {}
    seen: set[str] = set()
    budget = SourceBudget(xml, max_bytes)
    while pending:
        base, directory, references, depth = pending.popleft()
        if depth >= _MAX_DEPTH:
            continue
        for source in references:
            path = _local_file(directory, source)
            if path is None:
                continue
            key = _source_key(base, source)
            if key in seen:
                continue
            seen.add(key)
            try:
                if not path.is_file():
                    continue
                child = budget.read(key, path)
            except (OSError, UnicodeDecodeError):
                continue
            documents[key] = child
            if nested := _references(child):
                pending.append((key, path.parent, nested, depth + 1))
    return documents
