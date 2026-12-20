# Layout

The SBML layout package stores the positions and connections a viewer uses to draw a model. Each drawing object, or *glyph*, refers to a compartment, species or reaction. Moving a glyph leaves compartment volumes, species amounts and reaction rates unchanged.

Import layouts and glyphs from `sbmlutils.factory.layout`. Replace `from sbmlutils.layout.layout import Layout` with `from sbmlutils.factory.layout import Layout`. The shorter `from sbmlutils.layout import Layout` still works.

Run the examples in order in the same Python session. The first example saves a copy of the model as `template` before writing `pathway_layout.xml`. Later examples reuse the template or edit files from earlier steps.

## Canvas, compartment, species and reaction glyphs

Start with a single reaction, `A -> B`. The reaction glyph points to the reaction `step` and connects to `glyph_A` and `glyph_B`. Use **glyph IDs** for these connections so you can choose which occurrence of a species to connect.

```python
from copy import deepcopy
from pathlib import Path

from sbmlutils.factory import layout
from sbmlutils.factory import (
    Compartment,
    Model,
    ModelUnits,
    Reaction,
    Species,
    Units,
    create_model,
)
from sbmlutils.io import read_sbml

model = Model(
    sid="pathway",
    model_units=ModelUnits(substance=Units.mole, volume=Units.litre),
    compartments=[Compartment("cell", value=1.0, unit=Units.litre)],
    species=[
        Species("A", compartment="cell", initialAmount=1.0),
        Species("B", compartment="cell", initialAmount=0.0),
    ],
    reactions=[Reaction("step", equation="A -> B")],
    layouts=[
        layout.Layout(
            sid="pathway_layout",
            width=300,
            height=120,
            compartment_glyphs=[
                layout.CompartmentGlyph(
                    "glyph_cell", "cell", x=5, y=5, w=290, h=110, text="Cell"
                )
            ],
            species_glyphs=[
                layout.SpeciesGlyph("glyph_A", "A", x=35, y=50, text="A"),
                layout.SpeciesGlyph("glyph_B", "B", x=215, y=50, text="B"),
            ],
            reaction_glyphs=[
                layout.ReactionGlyph(
                    "glyph_step",
                    "step",
                    x=140,
                    y=50,
                    text="Step",
                    species_glyphs={
                        "glyph_A": layout.LAYOUT_ROLE_SUBSTRATE,
                        "glyph_B": layout.LAYOUT_ROLE_PRODUCT,
                    },
                )
            ],
        )
    ],
)
template = deepcopy(model)
result = create_model(model, Path("pathway_layout.xml"), raise_on_error=True)

doc = read_sbml(result.sbml_path)
stored_layout = doc.getModel().getPlugin("layout").getLayout(0)
assert stored_layout.getNumCompartmentGlyphs() == 1
assert stored_layout.getNumSpeciesGlyphs() == 2
assert stored_layout.getReactionGlyph(0).getNumSpeciesReferenceGlyphs() == 2
```

`Layout.width` and `height` define the canvas. On each glyph, `x` and `y` locate the bounding box and `w` and `h` set its size. The glyph has its own ID and points to a model element through `species`, `compartment` or `reaction`.

## Bounding boxes and text labels

Each factory glyph with `text` creates a `TextGlyph` linked to that graphical object. Inspect the stored geometry and label through the layout plugin:

```python
box = stored_layout.getSpeciesGlyph("glyph_A").getBoundingBox()
assert (box.getX(), box.getY(), box.getWidth(), box.getHeight()) == (35, 50, 50, 20)
label = stored_layout.getTextGlyph("tglyph_glyph_A")
assert label.getGraphicalObjectId() == "glyph_A"
assert label.getText() == "A"
assert stored_layout.getDimensions().getWidth() == 300.0
```

## Repeated species glyphs

To show `A` twice, give each glyph its own ID and reuse the species ID. Both glyphs refer to the same species, so the reaction stoichiometry stays the same.

```python
aliases = deepcopy(template)
aliases.sid = "pathway_aliases"
aliases.layouts[0].species_glyphs.append(
    layout.SpeciesGlyph("glyph_A_again", "A", x=35, y=85, text="A (same species)")
)
result = create_model(aliases, Path("pathway_aliases.xml"), raise_on_error=True)
doc = read_sbml(result.sbml_path)
sbml_model = doc.getModel()
diagram = sbml_model.getPlugin("layout").getLayout(0)
assert sbml_model.getNumSpecies() == 2
assert diagram.getSpeciesGlyph("glyph_A").getSpeciesId() == "A"
assert diagram.getSpeciesGlyph("glyph_A_again").getSpeciesId() == "A"
assert sbml_model.getReaction("step").getNumReactants() == 1
```

## Connections, roles and modifiers

`ReactionGlyph.species_glyphs` maps glyph IDs to roles. The factory creates a `SpeciesReferenceGlyph` and an initial straight-line curve for each connection. `substrate` and `product` indicate the reaction sides. Other available roles include `sidesubstrate`, `sideproduct`, `modifier`, `activator`, `inhibitor` and `undefined`.

This example adds an enzyme to the reaction's modifier list and the layout. To make the rate depend on the enzyme, you also need a kinetic law. The `activator` role only affects the drawing.

```python
activated = deepcopy(template)
activated.sid = "activated_pathway"
activated.species.append(
    Species("E", compartment="cell", initialAmount=0.1, boundaryCondition=True)
)
activated.reactions = [Reaction("step", equation="A -> B [E]")]
diagram = activated.layouts[0]
diagram.height = 180
diagram.compartment_glyphs[0].height = 170
diagram.species_glyphs.append(
    layout.SpeciesGlyph("glyph_E", "E", x=120, y=120, text="Enzyme")
)
diagram.reaction_glyphs[0].species_glyphs["glyph_E"] = layout.LAYOUT_ROLE_ACTIVATOR
result = create_model(activated, Path("activated_pathway.xml"), raise_on_error=True)
doc = read_sbml(result.sbml_path)
sbml_model = doc.getModel()
reaction = sbml_model.getPlugin("layout").getLayout(0).getReactionGlyph("glyph_step")
connection = reaction.getListOfSpeciesReferenceGlyphs().get("glyph_step__glyph_E")
assert connection.getRoleString() == "activator"
assert connection.getSpeciesGlyphId() == "glyph_E"
assert connection.getCurve().getNumCurveSegments() == 1
assert sbml_model.getReaction("step").getModifier(0).getSpecies() == "E"
segment = connection.getCurve().getCurveSegment(0)
assert (segment.getStart().getXOffset(), segment.getStart().getYOffset()) == (145, 120)
assert (segment.getEnd().getXOffset(), segment.getEnd().getYOffset()) == (150, 70)
```

## Multiple layouts of one model

Store alternative views in `Model.layouts`. Give each layout and glyph a unique ID. Both views use the same species and reaction, but the second places the product above the substrate.

```python
multiple = deepcopy(template)
multiple.sid = "alternative_views"
multiple.layouts.append(
    layout.Layout(
        "vertical",
        width=140,
        height=300,
        compartment_glyphs=[
            layout.CompartmentGlyph(
                "vertical_cell", "cell", x=5, y=5, w=130, h=290, text="Cell"
            )
        ],
        species_glyphs=[
            layout.SpeciesGlyph("vertical_A", "A", x=45, y=210, text="A"),
            layout.SpeciesGlyph("vertical_B", "B", x=45, y=30, text="B"),
        ],
        reaction_glyphs=[
            layout.ReactionGlyph(
                "vertical_step",
                "step",
                x=45,
                y=120,
                text="Step",
                species_glyphs={
                    "vertical_A": layout.LAYOUT_ROLE_SUBSTRATE,
                    "vertical_B": layout.LAYOUT_ROLE_PRODUCT,
                },
            )
        ],
    )
)
result = create_model(multiple, Path("alternative_views.xml"), raise_on_error=True)
doc = read_sbml(result.sbml_path)
plugin = doc.getModel().getPlugin("layout")
assert plugin.getNumLayouts() == 2
assert plugin.getLayout("vertical").getSpeciesGlyph("vertical_A").getSpeciesId() == "A"
```

## Custom curves and labels with libSBML

Use libSBML for graphical constructs beyond the factory's initial glyph placement. This example replaces one straight connection with a cubic Bezier curve. It also adds a label whose `originOfText` refers to a model species, so a viewer can display the species name instead of a fixed text string.

```python
import libsbml

from sbmlutils.io import write_sbml

doc = read_sbml(Path("pathway_layout.xml"))
sbml_model = doc.getModel()
sbml_model.getSpecies("B").setName("Product B")
diagram = sbml_model.getPlugin("layout").getLayout(0)

label = diagram.createTextGlyph()
label.setId("product_name")
label.setGraphicalObjectId("glyph_B")
label.setOriginOfTextId("B")
box = diagram.getSpeciesGlyph("glyph_B").getBoundingBox().clone()
box.setY(85)
box.setWidth(75)
label.setBoundingBox(box)

reaction = diagram.getReactionGlyph("glyph_step")
connection = reaction.getListOfSpeciesReferenceGlyphs().get("glyph_step__glyph_B")
curve = libsbml.Curve(3, 1, 1)
segment = curve.createCubicBezier()
segment.setStart(160, 60)
segment.setBasePoint1(185, 10)
segment.setBasePoint2(200, 10)
segment.setEnd(215, 60)
connection.setCurve(curve)
write_sbml(doc, Path("custom_layout.xml"))

custom_doc = read_sbml(Path("custom_layout.xml"))
diagram = custom_doc.getModel().getPlugin("layout").getLayout(0)
assert diagram.getTextGlyph("product_name").getOriginOfTextId() == "B"
connection = diagram.getReactionGlyph("glyph_step").getSpeciesReferenceGlyph(1)
assert (
    connection.getCurve().getCurveSegment(0).getTypeCode()
    == libsbml.SBML_LAYOUT_CUBICBEZIER
)
```

The curve's start, end and two control points determine its geometry. A `LineSegment` uses just start and end points. These drawing segments do not change the reaction's stoichiometry.

## Three-dimensional geometry

Set `depth` on `Layout` and pass `z` and `d` to the glyph constructors. On an existing glyph, change its size with `depth`. Whether you see the third dimension depends on your viewer.

Automatic reaction connectors start at `z=0`. This example uses libSBML to move the substrate connector's endpoint onto the raised species box.

```python
spatial_view = deepcopy(template)
spatial_view.sid = "spatial_view"
diagram = spatial_view.layouts[0]
diagram.depth = 80
diagram.compartment_glyphs[0].depth = 80
diagram.species_glyphs[0].z = 10
diagram.species_glyphs[0].depth = 5
result = create_model(spatial_view, Path("spatial_view.xml"), raise_on_error=True)
doc = read_sbml(result.sbml_path)
diagram = doc.getModel().getPlugin("layout").getLayout(0)
connection = diagram.getReactionGlyph("glyph_step").getSpeciesReferenceGlyph(0)
segment = connection.getCurve().getCurveSegment(0)
end = segment.getEnd()
segment.setEnd(end.getXOffset(), end.getYOffset(), 10)
write_sbml(doc, Path("spatial_view.xml"))

spatial_doc = read_sbml(Path("spatial_view.xml"))
diagram = spatial_doc.getModel().getPlugin("layout").getLayout(0)
box = diagram.getSpeciesGlyph("glyph_A").getBoundingBox()
assert diagram.getDimensions().getDepth() == 80.0
assert (box.getZ(), box.getDepth()) == (10.0, 5.0)
connection = diagram.getReactionGlyph("glyph_step").getSpeciesReferenceGlyph(0)
assert connection.getCurve().getCurveSegment(0).getEnd().getZOffset() == box.getZ()
```

## Editing an existing layout

Use `read_sbml` and `write_sbml` to preserve custom layout objects. Keep the `SBMLDocument` alive while editing them. The Rust backend of `sbml_to_model` supports factory-generated layouts, but the reference parser can omit layouts. See [round-trip limitations](../io.md#what-is-not-preserved).

See the [layout API](../api/factory.md#sbmlutils.factory.Layout) for factory signatures and `python -m examples.tiny.tiny` for a larger pathway. Rendering and image export with Cytoscape belong to the [cy3sbml Python package](https://pypi.org/project/cy3sbml/).
