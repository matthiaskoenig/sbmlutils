"""Adapt Level 3 Version 2 package IDs for Rust wheels before the ID fix."""

from __future__ import annotations

import re
from bisect import bisect_right
from typing import TYPE_CHECKING
from xml.parsers import expat

if TYPE_CHECKING:
    from sbmlutils.native import RustValidationReport

_BASE = "http://www.sbml.org/sbml/level3/"
_ELEMENTS = {
    "comp": {"submodel", "externalModelDefinition", "port", "deletion"},
    "fbc": {"geneProduct", "objective", "fluxBound"},
    "groups": {"group", "member"},
    "qual": {"qualitativeSpecies"},
    "layout": {"layout"},
}
_ATTRIBUTE = re.compile(rb"""\s+([^\s=/>]+)\s*=\s*(?:"[^"]*"|'[^']*')""")
_Columns = dict[int, list[tuple[int, int]]]


def package_snapshot(xml: str) -> tuple[str, _Columns]:
    """Qualify only affected IDs in a transient snapshot without reserializing."""
    if (
        f"{_BASE}version2/core" not in xml
        or not any(f"/version1/{pkg}/" in xml for pkg in _ELEMENTS)
        or "<!DOCTYPE" in xml
    ):
        return xml, {}

    raw = xml.encode()
    parser = expat.ParserCreate("UTF-8", " ")
    parser.namespace_prefixes = True
    changes: list[tuple[int, str]] = []
    root = True
    ignored_depth = 0

    def start(name: str, attributes: dict[str, str]) -> None:
        nonlocal root, ignored_depth
        namespace, _, rest = name.partition(" ")
        local, _, prefix = rest.partition(" ")
        if root:
            root = False
            if (
                namespace != f"{_BASE}version2/core"
                or local != "sbml"
                or attributes.get("version") != "2"
            ):
                parser.StartElementHandler = None
            return
        if ignored_depth or local in ("notes", "annotation"):
            ignored_depth += 1
            return
        if "id" not in attributes or not namespace.startswith(f"{_BASE}version1/"):
            return
        package = namespace.split("/")[-2]
        if local not in _ELEMENTS.get(package, ()) and not (
            package == "layout" and local.endswith("Glyph")
        ):
            return
        for key in attributes:
            if key.startswith(f"{namespace} id "):
                return
            if not prefix and key.startswith(f"{namespace} "):
                prefix = key.rpartition(" ")[2]
        if not prefix:
            return
        # The parser names the attribute, but only supplies the element's byte
        # offset. Skip entire quoted values, including embedded ' id=' strings.
        for match in _ATTRIBUTE.finditer(raw, parser.CurrentByteIndex):
            if match[1] == b"id":
                changes.append((match.start(1), f"{prefix}:"))
                break

    def end(_name: str) -> None:
        nonlocal ignored_depth
        if ignored_depth:
            ignored_depth -= 1

    parser.StartElementHandler = start
    parser.EndElementHandler = end
    try:
        parser.Parse(raw, True)
    except expat.ExpatError:
        # Keep malformed documents intact for the validator.
        return xml, {}
    if not changes:
        return xml, {}

    parts: list[str] = []
    columns: _Columns = {}
    previous = added = 0
    line = column = 1
    for offset, prefix in changes:
        segment = raw[previous:offset].decode()
        parts.extend((segment, prefix))
        if "\n" in segment:
            line += segment.count("\n")
            column = 1
            added = 0
        column += len(segment.rpartition("\n")[2])
        added += len(prefix)
        columns.setdefault(line, []).append((column, added))
        column += len(prefix)
        previous = offset
    parts.append(raw[previous:].decode())
    return "".join(parts), columns


def restore_columns(report: RustValidationReport, columns: _Columns) -> None:
    """Map findings after inserted namespace prefixes to their original columns."""
    for item in report["findings"]:
        if edits := columns.get(item["line"]):
            index = bisect_right(edits, item["column"], key=lambda edit: edit[0])
            if index:
                item["column"] -= edits[index - 1][1]
