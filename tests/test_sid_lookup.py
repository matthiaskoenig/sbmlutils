"""Look up and reference current model elements across edits and round trips."""

from copy import deepcopy
from pathlib import Path
from typing import assert_type

import pytest

from sbmlutils.console import quiet
from sbmlutils.factory import (
    AssignmentRule,
    Compartment,
    EventAssignment,
    ExternalModelDefinition,
    InitialAssignment,
    Model,
    ModelDefinition,
    ModelUnits,
    Objective,
    Parameter,
    Port,
    Reaction,
    SIdList,
    Species,
    Submodel,
)
from sbmlutils.io import validate_sbml
from sbmlutils.native import use_python, use_rust
from sbmlutils.parser import sbml_to_model
from sbmlutils.validation import ValidationOptions


@pytest.mark.parametrize("rust", [True, False])
def test_use_model_objects_during_construction(rust: bool) -> None:
    """Pass actual elements through both writers and read the serialized IDs back."""
    m = Model(
        "pathway",
        model_units=ModelUnits(
            time="second", volume="litre", substance="mole", extent="mole"
        ),
        objects=[Compartment("cell", 1.0, "litre", spatialDimensions=3)],
    )
    compartment = m.compartment
    assert_type(compartment.cell, Compartment)
    assert_type(m.compartments["cell"], Compartment)
    assert compartment.cell is m["cell"] is m.compartments[0]
    m.species.append(
        Species("A", compartment.cell, initialAmount=2.0, substanceUnit="mole")
    )
    m.reactions.append(Reaction("HK", "A ->", compartment=compartment.cell))
    assert_type(m.reaction.HK, Reaction)
    m.objectives.append(Objective("maxHK", fluxObjectives={m.reaction.HK: 1.0}))
    with quiet(), use_rust(allow_fallback=False) if rust else use_python():
        xml = m.get_sbml()
        assert validate_sbml(xml).is_valid()
        restored = sbml_to_model(xml)
    assert restored.species.A.compartment == "cell"
    assert restored.reaction.HK.compartment == "cell"
    assert restored.objective.maxHK.fluxObjectives[0].reaction == "HK"
    assert restored["HK"] is restored.reactions["HK"]


def test_dynamic_lists() -> None:
    """Mutations leave the current elements accessible in both views."""
    m = Model("m")
    group = m.parameters
    assert m.get("a") is None
    assert "a" not in dir(group)
    a, b, c = Parameter("a"), Parameter("b"), Parameter("c")
    group.append(a)
    assert m["a"] is group.a is a
    assert "a" in dir(group)
    assert a in group
    assert "a" in group
    assert group._ipython_key_completions_() == ["a"]
    assert m._ipython_key_completions_() == ["a"]
    m.parameter += [b]
    assert group is m.parameters
    group.reverse()
    assert m["b"] is group[0] is b
    group.extend([c])
    group.sort(key=lambda p: p.sid)
    assert m["c"] is group[-1] is c
    group[0:2] = [b]
    assert "a" not in m
    assert group[:] == [b, c]
    group[0] = a
    assert "b" not in m
    assert m._ipython_key_completions_() == ["a", "c"]
    del group[-1]
    assert group.get("c") is None
    group.insert(0, b)
    assert m["b"] is group.pop(0)
    assert "b" not in m
    group.remove(a)
    assert group.get("a") is None
    group.append(a)
    assert "a" in m
    group.clear()
    assert group.get("a") is None
    m.parameters = [c]
    assert m.parameter.c is c
    assert m.get("a") is None


def test_shared_and_copied_elements() -> None:
    """Rename in every live collection without touching deep copies or merged models."""
    p = Parameter("p", 1.0)
    m = Model("first", parameters=[p])
    other = Model("second", objects=[p])
    assert m["p"] is other["p"] is p
    clone = deepcopy(m)
    merged = Model.merge_definitions([m, Model("last")])
    assert merged["p"] is not p
    assert clone["p"] is not p
    p.sid = "k"
    for model in (m, other):
        assert model.parameter.k is p
        assert model.get("p") is None
        assert "p" not in dir(model.parameter)
    assert merged.parameter.p.sid == clone.parameter.p.sid == "p"
    clone.parameter.p.sid = "z"
    assert "p" not in clone
    assert merged["p"] is merged.parameter.p


def test_ambiguity_and_missing_ids() -> None:
    """Duplicates stay writable for diagnostics but lookup must never choose one."""
    parameters = SIdList([Parameter("append")])
    assert callable(parameters.append)
    assert parameters["append"] is parameters[0]
    with pytest.raises(KeyError, match="missing"):
        parameters["missing"]
    with pytest.raises(AttributeError, match="missing"):
        _ = parameters.missing
    parameters *= 2
    with pytest.raises(ValueError, match="Ambiguous SId 'append'"):
        parameters["append"]
    parameters *= 0
    assert parameters.get("append") is None
    m = Model("m", parameters=[Parameter("x"), Parameter("y")])
    assert m["x"] is m.parameter.x
    m.parameter.y.sid = "x"
    with pytest.raises(ValueError, match="Ambiguous SId 'x'"):
        m["x"]
    m.parameters.pop()
    assert m["x"] is m.parameters[0]
    with pytest.raises(KeyError, match="y"):
        m["y"]


def test_distinct_scopes() -> None:
    """A child definition has its own SIds and ports have a separate namespace."""
    child = ModelDefinition("child", parameters=[Parameter("k")])
    m = Model("m", model_definitions=[child], compartments=[Compartment("c", 1)])
    assert "k" not in m
    assert m.model_definition.child["k"] is child.parameter.k
    m.ports.append(Port("c", idRef=m.compartment.c))
    with pytest.raises(ValueError, match="Ambiguous SId 'c'"):
        m["c"]
    assert m.ports["c"].idRef == m.compartment.c.sid


def test_optional_ids_and_reference_values() -> None:
    """A reference captures the ID at construction, not a link into another model."""
    p = Parameter("k")
    rule = AssignmentRule(p, "1")
    m = Model("m", parameters=[p], rules=[rule])
    assert (
        rule.variable
        == InitialAssignment(p, 1).symbol
        == EventAssignment(p, 2).variable
        == "k"
    )
    assert m["k"] is p
    with pytest.raises(ValueError, match="without an SId"):
        Port("bad", idRef=rule)
    rule.sid = "assigned"
    assert m["assigned"] is rule
    rule.sid = None
    assert "assigned" not in m
    p.sid = "new"
    assert rule.variable == "k"


@pytest.mark.parametrize(
    "options", [ValidationOptions(), ValidationOptions.reference()]
)
def test_validate_comp_before_writing(
    tmp_path: Path, options: ValidationOptions
) -> None:
    """Validate a live hierarchy from the planned location without writing it."""
    path = tmp_path / "parent.xml"
    child = tmp_path / "child.xml"
    child.write_text(Model("child").get_sbml(), encoding="utf-8")
    m = Model(
        "parent",
        external_model_definitions=[
            ExternalModelDefinition("part", child.name, "child")
        ],
    )
    m.submodels.append(Submodel("instance", m.external_model_definition.part))
    with quiet():
        result = m.validate(options, filepath=path)
        assert result.is_valid(), result.errors
        with pytest.raises(ValueError, match="External comp"):
            m.validate(options, filepath=path, allow_external_models=False)
        m.submodel.instance.modelRef = "missing"
        assert not m.validate(options, filepath=path).is_valid()
    assert not path.exists()


@pytest.mark.parametrize(
    "options", [ValidationOptions(), ValidationOptions.reference()]
)
def test_validate_edited_port(options: ValidationOptions) -> None:
    """Resolve each comp port against its own current model definition."""
    child = ModelDefinition("child", parameters=[Parameter("k", 1, "dimensionless")])
    child.ports.append(Port("out", idRef=child.parameter.k))
    parent = Model(
        "parent", model_definitions=[child], submodels=[Submodel("instance", child)]
    )
    with quiet():
        assert parent.validate(options, sbml_version=2).is_valid()
        parent.model_definition.child.ports.out.idRef = "missing"
        invalid = parent.validate(options, sbml_version=2)
    assert 1020702 in {error.error_id for error in invalid.errors}
