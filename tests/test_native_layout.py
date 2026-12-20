"""Factory Layout v1 interoperability across the two document backends."""

from pathlib import Path

import libsbml
import pytest

from sbmlutils import factory as f
from sbmlutils.factory import layout
from sbmlutils.native import use_python, use_rust
from sbmlutils.parser import sbml_to_model


def _model() -> f.Model:
    return f.Model(
        "pathway",
        compartments=[f.Compartment("cell", value=1.0, unit=f.Units.litre)],
        species=[
            f.Species(sid, compartment="cell", initialAmount=1.0)
            for sid in ("A", "B", "E")
        ],
        reactions=[f.Reaction("r", equation="A -> B [E]")],
        layouts=[
            layout.Layout(
                "diagram",
                width=350,
                height=240,
                depth=7,
                name="Pathway",
                metaId="diagram_meta",
                compartment_glyphs=[
                    layout.CompartmentGlyph(
                        "box",
                        "cell",
                        4.25,
                        5.75,
                        3,
                        w=320,
                        h=220,
                        d=3,
                        text="Cell & medium",
                        sboTerm="SBO:0000002",
                    )
                ],
                species_glyphs=[
                    layout.SpeciesGlyph("ga", "A", 10, 70, text="A"),
                    layout.SpeciesGlyph("gb", "B", 250, 70, text="B"),
                    layout.SpeciesGlyph("ge", "E", 95, 10),
                ],
                reaction_glyphs=[
                    layout.ReactionGlyph(
                        "gr",
                        "r",
                        110,
                        70,
                        text="step",
                        species_glyphs={
                            "ga": "substrate",
                            "gb": "product",
                            "ge": "modifier",
                        },
                    )
                ],
            ),
            layout.Layout("secondary", width=100, height=100),
        ],
    )


def _layouts(path: Path) -> list[str]:
    """Normalize XML through the independent libSBML Layout plugin."""
    doc = libsbml.readSBMLFromFile(str(path))
    assert doc.getNumErrors() == 0, doc.getErrorLog().toString()
    plugin = doc.getModel().getPlugin("layout")
    return [plugin.getLayout(i).toSBML() for i in range(plugin.getNumLayouts())]


@pytest.mark.parametrize("version", [1, 2])
def test_native_layout_roundtrip(tmp_path: Path, version: int) -> None:
    """Compare reference and native geometry including generated child IDs."""
    source = tmp_path / "source.xml"
    target = tmp_path / "target.xml"
    with use_python():
        f.create_model(_model(), source, validate=False, sbml_version=version)
    expected = _layouts(source)
    assert len(expected) == 2
    with use_rust() as session:
        model = sbml_to_model(source)
        if not hasattr(session.core, "mathml_formula"):
            assert session.reads == 0
            assert any("layout" in d.message for d in model.preservation_diagnostics)
            return
        assert session.reads == 1, session.fallbacks
        assert model.layouts is not None
        diagram = model.layouts[0]
        assert diagram.compartment_glyphs[0].text == "Cell & medium"
        assert diagram.reaction_glyphs[0].species_glyphs == {
            "ga": "substrate",
            "gb": "product",
            "ge": "modifier",
        }
        f.create_model(model, target, validate=False, sbml_version=version)
        assert session.writes == 1, session.fallbacks
        assert _layouts(target) == expected
        diagram.species_glyphs[0].x += 5
        f.create_model(model, target, validate=False, sbml_version=version)
        updated = sbml_to_model(target)
        assert session.reads == session.writes == 2
        assert not session.fallbacks
        assert updated.layouts is not None
        assert updated.layouts[0].species_glyphs[0].x == 15
        assert _layouts(target) != expected


def test_native_layout_in_model_definition(tmp_path: Path) -> None:
    """A nested layout requires a declaration on the enclosing document."""
    diagram = layout.Layout(
        "nested",
        width=30,
        height=50,
        compartment_glyphs=[layout.CompartmentGlyph("gc", "c", 1, 1, w=20, h=40)],
    )
    child = f.ModelDefinition(
        "child", compartments=[f.Compartment("c", value=1.0)], layouts=[diagram]
    )
    target = tmp_path / "nested.xml"
    with use_rust() as session:
        f.create_model(
            f.Model("main", model_definitions=[child]), target, validate=False
        )
        model = sbml_to_model(target)
        if not hasattr(session.core, "mathml_formula"):
            assert session.reads == session.writes == 0
            assert session.fallbacks
            return
        assert session.reads == session.writes == 1, session.fallbacks
    assert model.layouts is None
    nested = model.model_definitions[0].layouts
    assert nested is not None
    assert nested[0].compartment_glyphs[0].sid == "gc"


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ('layout:id="tglyph_ga"', 'layout:id="custom_label"'),
        ('<layout:start layout:x="110"', '<layout:start layout:x="109"'),
    ],
)
def test_nonrepresentable_layout_delegates(tmp_path: Path, old: str, new: str) -> None:
    """An independently positioned curve or renamed label cannot be regenerated."""
    source = tmp_path / "diagram.xml"
    with use_python():
        f.create_model(_model(), source, validate=False, sbml_version=1)
    xml = source.read_text(encoding="utf-8")
    assert old in xml
    with use_rust() as session:
        model = sbml_to_model(xml.replace(old, new, 1))
        assert not session.reads
        assert session.fallbacks
        assert any("layout" in d.message for d in model.preservation_diagnostics)


@pytest.mark.parametrize(
    ("sid", "role"), [("missing", "product"), ("ga", "unspecified")]
)
def test_bad_layout_connection_is_named(tmp_path: Path, sid: str, role: str) -> None:
    """Neither backend should invent a segment for an unknown link or role."""
    model = _model()
    assert model.layouts is not None
    model.layouts[0].reaction_glyphs[0].species_glyphs[sid] = role
    for backend in (use_python, use_rust):
        with backend(), pytest.raises(ValueError, match=f"'{sid}'"):
            f.create_model(model, tmp_path / "bad.xml", validate=False)


def test_layout_metadata(tmp_path: Path) -> None:
    """CV terms on glyphs belong to the glyph, independently of the species."""
    from sbmlutils.metadata import BQB

    model = _model()
    assert model.layouts
    term = (BQB.IS, "https://identifiers.org/chebi:CHEBI:15377")
    model.layouts[0].species_glyphs[0].annotations = [term]
    target = tmp_path / "layout.xml"
    with use_rust() as backend:
        if not hasattr(backend.core, "annotation_terms"):
            pytest.skip("requires native metadata")
        f.create_model(model, target, sbml_version=2, validate=False)
        parsed = sbml_to_model(target)
    assert (backend.writes, backend.reads, backend.fallbacks) == (1, 1, [])
    assert parsed.layouts
    assert parsed.layouts[0].species_glyphs[0].annotations == [term]
    assert not parsed.species[0].annotations


@pytest.mark.parametrize("strict", [False, True])
def test_layout_reusable_after_3d_write(tmp_path: Path, strict: bool) -> None:
    """Both writers place connectors at depth midpoints and leave no SWIG state."""
    model = _model()
    assert model.layouts is not None
    diagram = model.layouts[0]
    diagram.depth = 60
    reaction = diagram.reaction_glyphs[0]
    reaction.z, reaction.depth = 40, 5
    for glyph in diagram.species_glyphs:
        glyph.z, glyph.depth = 10, 4
    path = tmp_path / "diagram.xml"
    with use_rust():
        f.create_model(model, path, strict=strict, validate=False)
    merged = f.Model.merge_definitions([model, f.Model("other")])
    assert merged.layouts is not None
    assert len(merged.layouts) == 2
    doc = libsbml.readSBMLFromFile(str(path))
    rg = doc.getModel().getPlugin("layout").getLayout(0).getReactionGlyph(0)
    assert rg.getNumSpeciesReferenceGlyphs() == 3
    for i in range(3):
        link = rg.getSpeciesReferenceGlyph(i)
        line = link.getCurve().getCurveSegment(0)
        expected = (12, 42.5) if link.getSpeciesGlyphId() == "ge" else (42.5, 12)
        assert (line.getStart().getZOffset(), line.getEnd().getZOffset()) == expected
