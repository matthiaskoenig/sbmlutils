"""Pyodide bindings for the sbmlutils-core WebAssembly JSON interface.

Installed as sbmlutils_core.py by runtime.mjs. The JavaScript adapter owns the
WASM instance and buffers. All user data crosses the boundary as JSON.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from _sbmlutils_wasm import request, version  # ty: ignore[import-not-found]

__version__ = version
CONTRACT = "sbmlutils/1"
VALIDATION_OPTIONS = True
VALIDATION_EXTENDED_REPORT = True
VALIDATION_PACKAGE_CORE_IDS = True
VALIDATION_SPECIFICATION = True
VALIDATION_PACKAGES = [
    f"http://www.sbml.org/sbml/level3/version1/{package}/version{v}"
    for package in (
        "layout",
        "render",
        "fbc",
        "comp",
        "distrib",
        "groups",
        "qual",
        "multi",
        "spatial",
        "l3v2extendedmath",
    )
    for v in ((1, 2, 3) if package == "fbc" else (1,))
]

type Fields = dict[str, Any]
type Sources = dict[str, str] | None
type Checks = dict[str, bool] | None


def run(data: bytes) -> bytes:
    """Execute a raw sbmlutils/1 JSON request."""
    return request(data.decode()).encode()


def _call(op: str, **fields: Any) -> Any:
    payload = json.dumps(
        {"contract": CONTRACT, "op": op, **fields},
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    )
    response = json.loads(request(payload))
    if not response["ok"]:
        raise ValueError(response["error"]["message"])
    return response["result"]


def _xml(source: str | bytes) -> str:
    return source.decode() if isinstance(source, bytes) else source


def build(model: Fields) -> str:
    """Serialize a portable Level 3 definition."""
    return _call("build", model=model)


def merge(models: list[Fields]) -> str:
    """Merge plain Core definitions into one document."""
    return _call("merge", models=models)


def inspect(source: str | bytes) -> Fields:
    """Return supported fields for inspection."""
    return _call("inspect", xml=_xml(source))


def summary(source: str | bytes) -> Fields:
    """Return model counts."""
    return _call("summary", xml=_xml(source))


def decode(source: str | bytes) -> Fields:
    """Decode a Core-only definition."""
    return _call("decode", xml=_xml(source))


def decode_document(source: str | bytes) -> Fields:
    """Decode a definition including supported package extensions."""
    return _call("decode_document", xml=_xml(source))


# The factory reader accepts raw MathML. Unlike PyO3 the WASM decoder does
# not inline the corresponding infix strings, so it calls mathml_formula later.
decode_factory = decode_document


def decode_fbc_v2(source: str | bytes) -> Fields:
    """Read an FBC version 1 document as version 2."""
    return _call("decode_fbc_v2", xml=_xml(source))


def decode_annotation(xml: str, meta_id: str = "") -> Fields:
    """Read supported RDF metadata."""
    return _call("decode_annotation", xml=xml, meta_id=meta_id)


def build_annotation(annotation: Fields, meta_id: str = "", *, version: int = 2) -> str:
    """Render an annotation fragment."""
    return _call(
        "build_annotation", annotation=annotation, meta_id=meta_id, version=version
    )


def annotation_resources(source: str | bytes) -> list[dict[str, str]]:
    """Read the owners and URIs of direct CV resources in an SBML document."""
    return _call("annotation_resources", xml=_xml(source))


def annotation_terms(xml: str, meta_id: str) -> list[Fields]:
    """Read the biological and model qualifiers of a fragment."""
    return _call("annotation_terms", xml=xml, meta_id=meta_id)


def edit(source: str | bytes, edits: list[Fields]) -> str:
    """Apply a batch of edits."""
    return _call("edit", xml=_xml(source), edits=edits)


def promote_local_variables(source: str | bytes, *, suffix: str = "_promoted") -> str:
    """Promote local parameters to model scope."""
    return _call("promote_local_variables", xml=_xml(source), suffix=suffix)


def flatten(source: str | bytes, *, sources: Sources = None) -> str:
    """Flatten a hierarchy with explicit dependencies only."""
    return _call("flatten", xml=_xml(source), sources=sources or {})


def validate(
    source: str | bytes, *, sources: Sources = None, options: Checks = None
) -> Fields:
    """Return a partial screening report and skipped checks."""
    return _call(
        "validate", xml=_xml(source), sources=sources or {}, options=options or {}
    )


def formula_mathml(text: str, *, symbols: list[str] | None = None) -> str:
    """Render an infix expression as MathML."""
    return _call("formula_mathml", text=text, symbols=symbols or [])


def mathml_formula(xml: str) -> str:
    """Read an infix expression from MathML."""
    return _call("mathml_formula", xml=xml)


def parse_equation(text: str) -> Fields:
    """Parse strict equation syntax."""
    return _call("parse_equation", text=text)


def parse_factory_equation(text: str) -> Fields:
    """Parse factory equation syntax."""
    return _call("parse_factory_equation", text=text)


def parse_unit(text: str) -> list[Fields]:
    """Parse a unit expression into factors."""
    return _call("parse_unit", text=text)


def format_unit(factors: list[Fields], format: str = "str") -> str:
    """Render unit factors as text or LaTeX."""
    return _call("format_unit", factors=factors, format=format)


@dataclass(frozen=True, slots=True, init=False)
class Document:
    """Immutable XML snapshot. The WASM engine reparses XML on each call."""

    xml: str

    def __init__(self, source: str | bytes) -> None:
        """Check the input before publishing the snapshot."""
        summary(source)
        object.__setattr__(self, "xml", _xml(source))

    @classmethod
    def from_model(cls, model: Fields) -> Document:
        """Create a snapshot from a portable model."""
        return cls(build(model))

    def decode(self) -> Fields:
        """Create an independent editable definition."""
        return decode_document(self.xml)

    def decode_factory(self) -> Fields:
        """Return the definition expected by the factory reader."""
        return decode_factory(self.xml)

    def edit(self, edits: list[Fields]) -> Document:
        """Return a new snapshot with the edits applied."""
        return Document(edit(self.xml, edits))

    def flatten(self, *, sources: Sources = None) -> str:
        """Flatten with explicitly supplied dependencies."""
        return flatten(self.xml, sources=sources)

    def validate(self, *, sources: Sources = None, options: Checks = None) -> Fields:
        """Check this snapshot with the specification profile by default."""
        return validate(
            self.xml,
            sources=sources,
            options={"specification": True, **(options or {})},
        )
