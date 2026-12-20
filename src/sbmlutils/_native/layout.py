"""Factory Layout v1 projection onto the portable SBML package tree.

The factory stores labels and species links on their owner and generates the
corresponding text glyphs and curves. Verify that reconstruction reproduces
those children before accepting an imported diagram.
"""

import math
from collections.abc import Iterator
from typing import Any

from sbmlutils.factory.layout import (
    CompartmentGlyph,
    Layout,
    ReactionGlyph,
    SpeciesGlyph,
)

from .package_reader import _fields, _items
from .package_writer import _list, _node
from .packages import Convert, Row

type _Glyph = CompartmentGlyph | SpeciesGlyph | ReactionGlyph
_KINDS = (
    ("compartment", "CompartmentGlyphs", CompartmentGlyph),
    ("species", "SpeciesGlyphs", SpeciesGlyph),
    ("reaction", "ReactionGlyphs", ReactionGlyph),
)


def _coordinate(value: Any) -> float:
    x = float(value)
    if not math.isfinite(x):
        raise ValueError("nonfinite Layout coordinate")
    return x


def _dimensions(obj: Layout | _Glyph, *, empty: bool = False) -> Row:
    return _node(
        "layout:dimensions",
        width=0 if empty else _coordinate(obj.width),
        height=0 if empty else _coordinate(obj.height),
        depth=0 if empty else _coordinate(obj.depth),
    )


def _box(glyph: _Glyph, *, empty: bool = False) -> Row:
    pos = _node(
        "layout:position",
        x=_coordinate(glyph.x),
        y=_coordinate(glyph.y),
        z=_coordinate(glyph.z),
    )
    return _node("layout:boundingBox", [pos, _dimensions(glyph, empty=empty)])


def _generated(
    tag: str, sid: str, version: int, children: list[Row], **fields: Any
) -> Row:
    node = _node(tag, children, id=sid, **fields)
    if version >= 2:
        attrs = node["attributes"]
        attrs["id"] = attrs.pop("layout:id")
    return node


def _label(glyph: _Glyph, version: int) -> Row:
    return _generated(
        "layout:textGlyph",
        f"tglyph_{glyph.sid}",
        version,
        [_box(glyph, empty=isinstance(glyph, ReactionGlyph))],
        graphicalObject=glyph.sid,
        text=glyph.text or None,
    )


def _links(
    glyph: ReactionGlyph, species: dict[str, SpeciesGlyph], version: int
) -> Iterator[Row]:
    for sid, role, start, end in glyph._segments(species):
        segment = _node(
            "layout:curveSegment",
            [
                _node("layout:start", x=start[0], y=start[1], z=start[2]),
                _node("layout:end", x=end[0], y=end[1], z=end[2]),
            ],
        )
        segment["attributes"] = {"xsi:type": "LineSegment"}
        curve = _node("layout:curve", [_node("layout:listOfCurveSegments", [segment])])
        yield _generated(
            "layout:speciesReferenceGlyph",
            f"{glyph.sid}__{sid}",
            version,
            [curve],
            speciesGlyph=sid,
            role=role,
        )


def write_layout(layout: Layout, version: int, named: Convert) -> Row:
    """Encode the factory diagram, including its derived labels and curves."""
    if type(layout) is not Layout or not layout.sid:
        raise ValueError("custom or anonymous Layout")
    children = [_dimensions(layout)]
    texts = []
    species = {obj.sid: obj for obj in layout.species_glyphs if obj.sid}
    for key, plural, cls in _KINDS:
        nodes = []
        for glyph in getattr(layout, key + "_glyphs"):
            if type(glyph) is not cls or not glyph.sid:
                raise ValueError("custom or anonymous layout glyph")
            if version == 1 and glyph.name is not None:
                raise ValueError("named graphical object requires L3V2")
            content = [_box(glyph)]
            if isinstance(glyph, ReactionGlyph):
                _list(
                    content,
                    "layout:listOfSpeciesReferenceGlyphs",
                    list(_links(glyph, species, version)),
                )
            nodes.append(named(glyph, "layout:" + key + "Glyph", key, content))
            if glyph.text is not None:
                texts.append(_label(glyph, version))
        _list(children, "layout:listOf" + plural, nodes)
    _list(children, "layout:listOfTextGlyphs", texts)
    return named(layout, "layout:layout", children=children)


def _check_generated(actual: Row, expected: Row) -> None:
    """Reject custom identifiers, metadata, positions or control points."""
    if actual["tag"] != expected["tag"] or actual.keys() - {
        "tag",
        "attributes",
        "children",
    }:
        raise ValueError("unsupported Layout child")
    attrs = dict(actual.get("attributes", {}))
    if (
        actual["tag"] == "layout:curveSegment"
        and attrs.get("xsi:type") == "layout:LineSegment"
    ):
        attrs["xsi:type"] = "LineSegment"
    for key, value in expected.get("attributes", {}).items():
        if key == "id" and "id" not in attrs:
            key = "layout:id"
        if key in {
            "layout:x",
            "layout:y",
            "layout:z",
            "layout:width",
            "layout:height",
            "layout:depth",
        }:
            default = 0 if key in {"layout:z", "layout:depth"} else None
            if math.isclose(
                _coordinate(attrs.pop(key, default)), float(value), rel_tol=1e-14
            ):
                continue
        elif attrs.pop(key, None) == value:
            continue
        raise ValueError(f"unrepresentable Layout attribute {key}")
    if attrs:
        raise ValueError("unrepresentable Layout metadata")
    for a, b in zip(
        actual.get("children", []), expected.get("children", []), strict=True
    ):
        _check_generated(a, b)


def _metadata(node: Row, key: str, named: Convert) -> Row:
    fields = named(node, key)
    if fields.pop("keyValuePairs"):
        raise ValueError("unsupported Layout annotation")
    if not fields["sid"] or (key and not fields.get(key)):
        raise ValueError("missing Layout identifier or reference")
    return fields


def _geometry(node: Row) -> Row:
    if node.get("children"):
        raise ValueError("unexpected Layout geometry child")
    if node["tag"] == "layout:dimensions":
        fields = _fields(node, "width height depth")
        return {
            "width": _coordinate(fields["width"]),
            "height": _coordinate(fields["height"]),
            "depth": _coordinate(fields.get("depth", 0)),
        }
    if node["tag"] == "layout:position":
        fields = _fields(node, "x y z")
        return {
            "x": _coordinate(fields["x"]),
            "y": _coordinate(fields["y"]),
            "z": _coordinate(fields.get("z", 0)),
        }
    raise ValueError("unknown Layout geometry")


def _children(node: Row) -> dict[str, Row]:
    children = node.get("children", [])
    result = {child["tag"]: child for child in children}
    if len(children) != len(result):
        raise ValueError("duplicate Layout child")
    return result


def _group(children: Row, plural: str, tag: str) -> list[Row]:
    group = children.pop("layout:listOf" + plural, None)
    if group is None:
        return []
    _fields(group, "")
    return _items(group, "layout:" + tag)


def read_layout(node: Row, version: int, named: Convert) -> Layout:
    """Accept only diagrams whose geometry and references the factory can retain."""
    children = _children(node)
    dimensions = _geometry(children.pop("layout:dimensions"))
    diagram = Layout(**_metadata(node, "", named), **dimensions)
    glyphs: dict[str, _Glyph] = {}
    species: dict[str, SpeciesGlyph] = {}
    for key, plural, cls in _KINDS:
        for item in _group(children, plural, key + "Glyph"):
            fields = _metadata(item, key, named)
            if version == 1 and fields["name"] is not None:
                raise ValueError("named graphical object requires L3V2")
            content = _children(item)
            box = content.pop("layout:boundingBox")
            _fields(box, "")
            geometry = _children(box)
            pos = _geometry(geometry.pop("layout:position"))
            size = _geometry(geometry.pop("layout:dimensions"))
            glyph = cls(
                **fields, **pos, w=size["width"], h=size["height"], d=size["depth"]
            )
            sid = fields["sid"]
            if sid in glyphs or geometry:
                raise ValueError("duplicate Layout glyph or unsupported geometry")
            if isinstance(glyph, SpeciesGlyph):
                species[sid] = glyph
            if isinstance(glyph, ReactionGlyph):
                refs = _group(
                    content, "SpeciesReferenceGlyphs", "speciesReferenceGlyph"
                )
                for ref in refs:
                    attrs = ref["attributes"]
                    glyph.species_glyphs[attrs["layout:speciesGlyph"]] = attrs[
                        "layout:role"
                    ]
                for ref, expected in zip(
                    refs, _links(glyph, species, version), strict=True
                ):
                    _check_generated(ref, expected)
            if content:
                raise ValueError("unsupported Layout glyph children")
            glyphs[sid] = glyph
            getattr(diagram, key + "_glyphs").append(glyph)
    for label in _group(children, "TextGlyphs", "textGlyph"):
        attrs = label["attributes"]
        owner = glyphs[attrs["layout:graphicalObject"]]
        if owner.text is not None:
            raise ValueError("multiple labels on one glyph")
        owner.text = attrs.get("layout:text", "")
        _check_generated(label, _label(owner, version))
    if children:
        raise ValueError("unsupported Layout child")
    return diagram
