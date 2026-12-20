"""Utilities for the creation and work with layout models."""

from __future__ import annotations

from collections.abc import Iterator

from sbmlutils._libsbml import libsbml
from sbmlutils.factory._core import (
    OptionalAnnotationsType,
    Sbase,
    _sid_ref,
)
from sbmlutils.factory.core_elements import Compartment, Reaction, Species

__all__ = [
    "LAYOUT_ROLE_ACTIVATOR",
    "LAYOUT_ROLE_INHIBITOR",
    "LAYOUT_ROLE_MODIFIER",
    "LAYOUT_ROLE_PRODUCT",
    "LAYOUT_ROLE_SIDEPRODUCT",
    "LAYOUT_ROLE_SIDESUBSTRATE",
    "LAYOUT_ROLE_SUBSTRATE",
    "LAYOUT_ROLE_UNDEFINED",
    "LAYOUT_VERSION",
    "CompartmentGlyph",
    "Layout",
    "ReactionGlyph",
    "SpeciesGlyph",
]

LAYOUT_VERSION = 1

LAYOUT_ROLE_SUBSTRATE = "substrate"
LAYOUT_ROLE_PRODUCT = "product"
LAYOUT_ROLE_SIDESUBSTRATE = "sidesubstrate"
LAYOUT_ROLE_SIDEPRODUCT = "sideproduct"
LAYOUT_ROLE_MODIFIER = "modifier"
LAYOUT_ROLE_ACTIVATOR = "activator"
LAYOUT_ROLE_INHIBITOR = "inhibitor"
LAYOUT_ROLE_UNDEFINED = "undefined"

type _Point = tuple[float, float, float]
_SUBSTRATES = {LAYOUT_ROLE_SUBSTRATE, LAYOUT_ROLE_SIDESUBSTRATE}
_PRODUCTS = {LAYOUT_ROLE_PRODUCT, LAYOUT_ROLE_SIDEPRODUCT}
_MODIFIERS = {LAYOUT_ROLE_MODIFIER, LAYOUT_ROLE_ACTIVATOR, LAYOUT_ROLE_INHIBITOR}


class SpeciesGlyph(Sbase):
    """SpeciesGlyph."""

    def __init__(
        self,
        sid: str,
        species: str | Species,
        x: float,
        y: float,
        z: float = 0,
        w: float = 50,
        h: float = 20,
        d: float = 0,
        text: str | None = None,
        name: str | None = None,
        sboTerm: str | None = None,
        metaId: str | None = None,
        *,
        annotations: OptionalAnnotationsType = None,
        notes: str | None = None,
    ):
        """Construct SpeciesGlyph."""
        super().__init__(
            sid=sid,
            name=name,
            sboTerm=sboTerm,
            metaId=metaId,
            annotations=annotations,
            notes=notes,
        )
        self.species = _sid_ref(species)
        self.x = x
        self.y = y
        self.z = z
        self.width = w
        self.height = h
        self.depth = d
        self.text = text

    def _set_glyph_fields(
        self, obj: libsbml.SpeciesGlyph, layout: libsbml.Layout, model: libsbml.Model
    ) -> None:
        """Set fields."""
        super()._set_fields(obj, model)
        obj.setSpeciesId(self.species)
        bb = _create_bounding_box(
            layout,
            x=self.x,
            y=self.y,
            z=self.z,
            width=self.width,
            height=self.height,
            depth=self.depth,
        )
        obj.setBoundingBox(bb)
        # text glyph
        if self.text is not None:
            t_glyph = layout.createTextGlyph()
            t_glyph.setId(f"tglyph_{self.sid}")
            t_glyph.setGraphicalObjectId(self.sid)
            t_glyph.setText(self.text)

            bb = _create_bounding_box(
                layout,
                x=self.x,
                y=self.y,
                z=self.z,
                width=self.width,
                height=self.height,
                depth=self.depth,
            )
            t_glyph.setBoundingBox(bb)


class CompartmentGlyph(Sbase):
    """CompartmentGlyph."""

    def __init__(
        self,
        sid: str,
        compartment: str | Compartment,
        x: float,
        y: float,
        z: float = 0,
        w: float = 200,
        h: float = 200,
        d: float = 0,
        text: str | None = None,
        name: str | None = None,
        sboTerm: str | None = None,
        metaId: str | None = None,
        *,
        annotations: OptionalAnnotationsType = None,
        notes: str | None = None,
    ):
        """Construct CompartmentGlyph."""
        super().__init__(
            sid=sid,
            name=name,
            sboTerm=sboTerm,
            metaId=metaId,
            annotations=annotations,
            notes=notes,
        )
        self.compartment = _sid_ref(compartment)
        self.x = x
        self.y = y
        self.z = z
        self.width = w
        self.height = h
        self.depth = d
        self.text = text

    def _set_glyph_fields(
        self,
        obj: libsbml.CompartmentGlyph,
        layout: libsbml.Layout,
        model: libsbml.Model,
    ) -> None:
        """Set fields."""
        super()._set_fields(obj, model)
        obj.setCompartmentId(self.compartment)
        bb = _create_bounding_box(
            layout,
            x=self.x,
            y=self.y,
            z=self.z,
            width=self.width,
            height=self.height,
            depth=self.depth,
        )
        obj.setBoundingBox(bb)
        # text glyph
        if self.text is not None:
            t_glyph = layout.createTextGlyph()
            t_glyph.setId(f"tglyph_{self.sid}")
            t_glyph.setGraphicalObjectId(self.sid)
            t_glyph.setText(self.text)
            bb = _create_bounding_box(
                layout,
                x=self.x,
                y=self.y,
                z=self.z,
                width=self.width,
                height=self.height,
                depth=self.depth,
            )
            t_glyph.setBoundingBox(bb)


class ReactionGlyph(Sbase):
    """ReactionGlyph."""

    def __init__(
        self,
        sid: str,
        reaction: str | Reaction,
        x: float,
        y: float,
        z: float = 0,
        species_glyphs: dict[str, str] | None = None,
        w: float = 20,
        h: float = 20,
        d: float = 0,
        text: str | None = None,
        name: str | None = None,
        sboTerm: str | None = None,
        metaId: str | None = None,
        *,
        annotations: OptionalAnnotationsType = None,
        notes: str | None = None,
    ):
        """Construct ReactionGlyph."""
        super().__init__(
            sid=sid,
            name=name,
            sboTerm=sboTerm,
            metaId=metaId,
            annotations=annotations,
            notes=notes,
        )
        self.reaction: str = _sid_ref(reaction)
        self.x: float = x
        self.y: float = y
        self.z: float = z
        self.width: float = w
        self.height: float = h
        self.depth: float = d

        self.text: str | None = text
        self.species_glyphs: dict[str, str] = species_glyphs if species_glyphs else {}

    def _set_glyph_fields(
        self,
        obj: libsbml.ReactionGlyph,
        layout: libsbml.Layout,
        model: libsbml.Model,
        species: dict[str, SpeciesGlyph],
    ) -> None:
        super()._set_fields(obj, model)
        obj.setReactionId(self.reaction)
        bb = _create_bounding_box(
            layout,
            x=self.x,
            y=self.y,
            z=self.z,
            width=self.width,
            height=self.height,
            depth=self.depth,
        )
        obj.setBoundingBox(bb)

        # text glyph
        if self.text is not None:
            t_glyph = layout.createTextGlyph()
            t_glyph.setId(f"tglyph_{self.sid}")
            t_glyph.setGraphicalObjectId(self.sid)
            t_glyph.setText(self.text)
            bb = _create_bounding_box(
                layout, x=self.x, y=self.y, z=self.z, width=0, height=0, depth=0
            )
            t_glyph.setBoundingBox(bb)

        for sg_id, role, start, end in self._segments(species):
            srg: libsbml.SpeciesReferenceGlyph = obj.createSpeciesReferenceGlyph()
            srg.setId(obj.getId() + "__" + sg_id)
            srg.setSpeciesGlyphId(sg_id)
            srg.setRole(role)
            line = srg.createLineSegment()
            line.setStart(*start)
            line.setEnd(*end)

    def _segments(
        self, species: dict[str, SpeciesGlyph]
    ) -> Iterator[tuple[str, str, _Point, _Point]]:
        """Compute the same edge-to-edge connections for both document writers."""
        dx = dy = 0.0
        for sid, role in self.species_glyphs.items():
            if sid not in species:
                raise ValueError(
                    f"Unknown species glyph '{sid}' on reaction glyph '{self.sid}'"
                )
            glyph = species[sid]
            if role in _SUBSTRATES:
                dx += self.x - glyph.x
                dy += self.y - glyph.y
            elif role in _PRODUCTS:
                dx += glyph.x - self.x
                dy += glyph.y - self.y

        # A balanced or modifier-only reaction points down. Otherwise the
        # dominant axis of the net substrate-to-product vector sets the flow.
        if max(abs(dx), abs(dy)) < 1e-6:
            flow = (0, 1)
        elif abs(dx) >= abs(dy):
            flow = (1 if dx >= 0 else -1, 0)
        else:
            flow = (0, 1 if dy >= 0 else -1)
        for sid, role in self.species_glyphs.items():
            glyph = species[sid]
            if role in _MODIFIERS:
                # A modifier points towards the reaction, perpendicular to flow.
                if flow[0]:
                    above = glyph.y + glyph.height / 2 <= self.y + self.height / 2
                    nx, ny = 0, 1 if above else -1
                else:
                    left = glyph.x + glyph.width / 2 < self.x + self.width / 2
                    nx, ny = 1 if left else -1, 0
                start, end = _edge(glyph, nx, ny), _edge(self, -nx, -ny)
            else:
                nx, ny = flow
                if role in _SUBSTRATES or role == LAYOUT_ROLE_UNDEFINED:
                    nx, ny = -nx, -ny
                elif role not in _PRODUCTS:
                    raise ValueError(
                        f"Invalid layout role '{role}' on species glyph '{sid}'"
                    )
                start, end = _edge(self, nx, ny), _edge(glyph, -nx, -ny)
            yield sid, role, start, end


def _edge(glyph: SpeciesGlyph | ReactionGlyph, nx: int, ny: int) -> _Point:
    """Get the midpoint of the rectangle edge facing the given unit vector."""
    return (
        glyph.x + glyph.width * ((1 + nx) / 2),
        glyph.y + glyph.height * ((1 + ny) / 2),
        glyph.z + glyph.depth / 2,
    )


class Layout(Sbase):
    """Layout."""

    def __init__(
        self,
        sid: str,
        width: float,
        height: float,
        compartment_glyphs: list[CompartmentGlyph] | None = None,
        species_glyphs: list[SpeciesGlyph] | None = None,
        reaction_glyphs: list[ReactionGlyph] | None = None,
        depth: int = 0,
        name: str | None = None,
        sboTerm: str | None = None,
        metaId: str | None = None,
        *,
        annotations: OptionalAnnotationsType = None,
        notes: str | None = None,
    ):
        """Create a layout."""
        super().__init__(
            sid=sid,
            name=name,
            sboTerm=sboTerm,
            metaId=metaId,
            annotations=annotations,
            notes=notes,
        )
        self.width = float(width)
        self.height = float(height)
        self.depth = float(depth)
        self.compartment_glyphs = compartment_glyphs if compartment_glyphs else []
        self.species_glyphs = species_glyphs if species_glyphs else []
        self.reaction_glyphs = reaction_glyphs if reaction_glyphs else []

    def create_sbml(self, model: libsbml.Model) -> libsbml.Layout:
        """Create SBML in model."""
        layout_model: libsbml.LayoutModelPlugin = model.getPlugin("layout")
        if not layout_model:
            doc: libsbml.SBMLDocument = model.getSBMLDocument()
            doc.enablePackage(
                f"http://www.sbml.org/sbml/level3/version1/layout/version{LAYOUT_VERSION}",
                "layout",
                True,
            )
            doc.setPackageRequired("layout", False)
            layout_model = model.getPlugin("layout")

        layout: libsbml.Layout = layout_model.createLayout()
        self._set_fields(layout, model)

        return layout

    def _set_fields(self, sbase: libsbml.Layout, model: libsbml.Model) -> None:
        super()._set_fields(sbase, model)
        dim: libsbml.Dimensions = libsbml.Dimensions(
            sbase.getLevel(), sbase.getVersion(), sbase.getPackageVersion()
        )
        dim.setWidth(self.width)
        dim.setHeight(self.height)
        dim.setDepth(self.depth)
        sbase.setDimensions(dim)

        for c_item in self.compartment_glyphs:
            c_glyph: libsbml.CompartmentGlyph = sbase.createCompartmentGlyph()
            c_item._set_glyph_fields(c_glyph, sbase, model)

        for s_item in self.species_glyphs:
            s_glyph: libsbml.SpeciesGlyph = sbase.createSpeciesGlyph()
            s_item._set_glyph_fields(s_glyph, sbase, model)

        species = {glyph.sid: glyph for glyph in self.species_glyphs if glyph.sid}
        for r_item in self.reaction_glyphs:
            r_glyph: libsbml.ReactionGlyph = sbase.createReactionGlyph()
            r_item._set_glyph_fields(r_glyph, sbase, model, species)


def _create_bounding_box(
    layout: libsbml.Layout,
    x: float,
    y: float,
    width: float,
    height: float,
    z: float = 0,
    depth: float = 0,
) -> libsbml.BoundingBox:
    """Create the BoundingBox object."""
    bb: libsbml.BoundingBox = libsbml.BoundingBox(
        layout.getLevel(), layout.getVersion(), layout.getPackageVersion()
    )
    bb.setX(float(x))
    bb.setY(float(y))
    bb.setZ(float(z))
    bb.setWidth(float(width))
    bb.setHeight(float(height))
    bb.setDepth(float(depth))
    return bb
