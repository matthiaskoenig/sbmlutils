"""Compact model authoring uses the same elements and writers as explicit lists."""

from pathlib import Path
from typing import assert_type

import pytest

from sbmlutils.console import quiet
from sbmlutils.factory import (
    Compartment,
    ExchangeReaction,
    Layout,
    Model,
    ModelDefinition,
    ModelUnits,
    Parameter,
    Reaction,
    Species,
    Submodel,
    Unit,
    UnitDefinition,
    Units,
    create_model,
    unit,
)
from sbmlutils.io import read_sbml
from sbmlutils.native import use_python, use_rust
from sbmlutils.parser import sbml_to_model


@pytest.mark.parametrize("rust", [True, False])
def test_compact_model_roundtrip(tmp_path: Path, rust: bool) -> None:
    """Class attributes become unit IDs in both authored and reloaded models."""

    class U(Units):
        mmole = unit()
        per_min = unit("1/min", name="inverse minute", metaId="meta_rate")
        minute = "min"

    model = Model(
        "decay",
        units=U,
        model_units=ModelUnits(
            time=U.minute, extent=U.mmole, substance=U.mmole, volume=U.litre
        ),
    )
    assert_type(U.mmole, UnitDefinition)
    assert model.unit.mmole is U.mmole
    assert model.unit.mmole.definition == "mmole"
    assert model.unit.per_min.name == "inverse minute"
    assert model.unit.litre.sid == "litre"
    assert model.unit.metre.sid == "metre"

    cell = model.add(Compartment("cell", 1, U.litre, spatialDimensions=3))
    assert_type(cell, Compartment)
    assert cell is model["cell"]
    a = Species("A", cell, initialAmount=1, hasOnlySubstanceUnits=True)
    k = Parameter("k", 0.1, U.per_min)
    assert model.add(a, k) == (a, k)
    model.add(
        Reaction("loss", "A ->", formula="k * A", compartment=model.compartment.cell)
    )
    assert model.species.A is a
    assert model.parameter.k is k
    path = tmp_path / "decay.xml"
    with quiet(), use_rust(allow_fallback=False) if rust else use_python():
        create_model(model, path, raise_on_error=True)
        restored = sbml_to_model(path)
    doc = read_sbml(path)
    sbml = doc.getModel()
    assert sbml.getNumUnitDefinitions() == 3
    assert sbml.getTimeUnits() == "minute"
    assert sbml.getParameter("k").getUnits() == "per_min"
    assert sbml.getUnitDefinition("per_min").getName() == "inverse minute"
    assert sbml.getUnitDefinition("per_min").getMetaId() == "meta_rate"
    assert restored.reaction.loss.compartment == "cell"
    assert restored.species.A.compartment == "cell"


def test_unit_forms_and_inheritance() -> None:
    """Keep explicit factors, inherited declarations and different attribute names."""

    class Shared(Units):
        concentration = unit(units=[Unit("mole", scale=-3), Unit("litre", exponent=-1)])
        duration = UnitDefinition("t", "second", notes="Measured duration")

    class U(Shared):
        velocity = unit("metre/second")

    m = Model("m", units=U)
    assert m.unit.t is Shared.duration
    assert m.unit.t.notes
    assert m.unit.velocity is U.velocity
    assert m.unit.concentration.name is None
    with quiet():
        doc = read_sbml(m.get_sbml())
    factors = doc.getModel().getUnitDefinition("concentration")
    assert factors.getUnit(0).getScale() == -3
    assert factors.getUnit(1).getExponent() == -1


def test_add_to_a_model_with_mapping_and_iterable() -> None:
    """Mix a unit mapping, existing lists, generated elements and later edits."""
    model = Model(
        "m",
        units={"per_s": "1/second"},
        parameters=[Parameter("p")],
        objects=(Parameter(f"p{i}") for i in range(2)),
    )
    model.add(Parameter("k", 1, model.unit.per_s))
    assert model.parameter.k.unit is model.unit.per_s
    assert [p.sid for p in model.parameters] == ["p", "p0", "p1", "k"]
    model.add(UnitDefinition("minute", "min"))
    assert model.unit.minute.definition == "min"
    model.add(ExchangeReaction("A"), Layout("diagram", width=100, height=50))
    assert model.reaction.EX_A is model.reactions[0]
    assert model.layouts is not None
    assert model.layouts["diagram"] is model["diagram"]


def test_add_checks_the_whole_batch() -> None:
    """Unsupported objects and nested comp definitions leave existing lists intact."""
    child = ModelDefinition("child")
    with pytest.raises(ValueError, match=r"model_definitions.*not supported"):
        child.add(Parameter("p"), ModelDefinition("nested"))
    assert "p" not in child
    with pytest.raises(ValueError, match="no field"):
        child.add(Parameter("p"), Model("other"))
    assert child.parameters == []
    child.add(Parameter("p", 1, "dimensionless"))
    parent = Model("parent")
    parent.add(child, Submodel("instance", child))
    assert parent.model_definition.child.parameter.p is child.parameter.p
    assert parent.submodel.instance.modelRef == "child"
