"""Regression tests for factory identifiers and package settings."""

import libsbml
import pytest

from sbmlutils.factory import (
    AlgebraicRule,
    AssignmentRule,
    Model,
    Parameter,
    Uncertainty,
    create_objects,
)
from sbmlutils.factory.layout import Layout, SpeciesGlyph
from sbmlutils.utils import create_metaid


def test_rule_identifiers() -> None:
    """Keep anonymous rules distinct from each other and their targets."""
    doc = libsbml.SBMLDocument(3, 2)
    model = doc.createModel()
    objects = create_objects(
        model,
        [
            Parameter("x", 1, constant=False),
            AssignmentRule("x", "2"),
            AlgebraicRule(None, "x"),
            AlgebraicRule(None, "x + 1"),
        ],
    )
    assert list(objects) == [
        "x",
        "assignmentRule[1]",
        "algebraicRule[2]",
        "algebraicRule[3]",
    ]
    for obj in objects.values():
        assert obj.setMetaId(create_metaid(obj)) == libsbml.LIBSBML_OPERATION_SUCCESS
    reloaded = libsbml.readSBMLFromString(libsbml.writeSBMLToString(doc))
    restored = reloaded.getModel()
    assert restored.getParameter("x").getMetaId() == "meta_x"
    rule_ids = {rule.getMetaId() for rule in restored.getListOfRules()}
    assert len(rule_ids) == 3
    assert "meta_x" not in rule_ids
    assert all(rule_ids)


def test_missing_distrib_package() -> None:
    """Direct element creation explains the missing package."""
    doc = libsbml.SBMLDocument(3, 2)
    model = doc.createModel()
    with pytest.raises(ValueError, match="does not declare the distrib package"):
        Parameter("x", 1, uncertainties=[Uncertainty()]).create_sbml(model)


def test_model_string() -> None:
    """Include the model identifier in diagnostics."""
    assert str(Model("example")) == "Model(example)"


@pytest.mark.parametrize("version", [1, 2])
def test_layout_dimensions(version: int) -> None:
    """Use the layout's version for dimensions and bounding boxes."""
    doc = libsbml.SBMLDocument(3, version)
    model = doc.createModel()
    model.createSpecies().setId("s")
    Layout(
        "L", 100, 50, species_glyphs=[SpeciesGlyph("g", "s", 1, 2, text="S")]
    ).create_sbml(model)
    reloaded = libsbml.readSBMLFromString(libsbml.writeSBMLToString(doc))
    layout = reloaded.getModel().getPlugin("layout").getLayout(0)
    assert layout.getDimensions().getWidth() == 100
    for glyph in layout.getSpeciesGlyph(0), layout.getTextGlyph(0):
        box = glyph.getBoundingBox()
        assert box.getVersion() == version
        assert box.getX() == 1
