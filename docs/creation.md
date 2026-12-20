# Model creation

Define a model in Python with `Model`, then call `create_model` to validate it and write an SBML file.

## The model definition

This example models the conversion of glucose (`glc`) to glucose 6-phosphate (`g6p`) in one compartment. The `equation` specifies which species participate. The `formula` sets the reaction rate in millimoles per minute.

```python
from pathlib import Path

from sbmlutils.factory import (
    Compartment,
    Model,
    ModelUnits,
    Parameter,
    Reaction,
    Species,
    UnitDefinition,
    Units,
    create_model,
)


class U(Units):
    """Units of the model."""

    min = UnitDefinition("min")
    mmole = UnitDefinition("mmole")
    l = UnitDefinition("l", "liter")
    mM = UnitDefinition("mM", "mmole/liter")
    mmole_per_min = UnitDefinition("mmole_per_min", "mmole/min")


model = Model(
    sid="glycolysis",
    name="minimal glycolysis model",
    notes="""
    # Minimal glycolysis model
    Glucose is taken up and phosphorylated.
    """,
    units=U,
    model_units=ModelUnits(time=U.min, extent=U.mmole, substance=U.mmole, volume=U.l),
    compartments=[
        Compartment("cell", value=1.0, unit=U.l, name="cell", constant=True),
    ],
    species=[
        Species(
            "glc", initialConcentration=5.0, compartment="cell", substanceUnit=U.mmole
        ),
        Species(
            "g6p", initialConcentration=0.0, compartment="cell", substanceUnit=U.mmole
        ),
    ],
    parameters=[
        Parameter("Vmax", 1.0, U.mmole_per_min),
        Parameter("Km", 0.1, U.mM),
    ],
    reactions=[
        Reaction(
            "GK",
            name="glucokinase",
            equation="glc -> g6p",
            formula=("Vmax * glc / (Km + glc)", U.mmole_per_min),
        ),
    ],
)

result = create_model(model=model, filepath=Path("glycolysis.xml"))
```

`create_model` returns a `FactoryResult` with the output path (`sbml_path`) and the created `Model`. It [validates the model](validation.md) by default. See [How it works](architecture.md#creating-a-model) for the construction steps and tips for large models.

To protect a previous version of your model, write with `atomic=True`. The factory validates the new file with your selected checks (Rust by default) before replacing the old one. If validation fails, catch `SBMLValidationError` and inspect its `result`. [Validation options](validation.md#while-the-model-is-created) let you choose a different profile.

```python
result = create_model(model, Path("glycolysis.xml"), atomic=True)
print(result.writer_backend, result.writer_fallbacks)
```

### Optional output files

By default, `create_model` writes only SBML. Choose additional outputs independently. Each uses the final SBML file, including any annotations applied from a spreadsheet.

```python
result = create_model(
    model=model,
    filepath=Path("glycolysis.xml"),
    create_antimony=True,
    create_markdown=True,
    create_report=True,
)
```

| Option | File | Result field |
| --- | --- | --- |
| [`create_antimony`](io/antimony.md) | `glycolysis.ant` | `antimony_path` |
| [`create_markdown`](ode.md) | `glycolysis.md` | `markdown_path` |
| [`create_report`](reports.md) | `glycolysis.html` | `report_path` |

A disabled output has a `None` path. For models without kinetic laws, leave `create_markdown` off.

### Add elements programmatically

You can pass elements to the constructor or build collections later in a loop.

```python
model.species += [
    Species(
        f"s{k}", initialConcentration=0.0, compartment="cell", substanceUnit=U.mmole
    )
    for k in range(10)
]
```

Use `objects=[...]` to pass a mix of elements. The factory sorts them into collections by type.

## The elements

| Element | Purpose |
| --- | --- |
| `Compartment` | a compartment, `value` is its size |
| `Species` | a species, given as `initialConcentration` or `initialAmount` |
| `Parameter` | a parameter, `value` is a number or a formula |
| `Reaction` | a reaction, with an `equation` and a rate `formula` |
| `InitialAssignment` | the initial value of a symbol as a formula |
| `AssignmentRule`, `RateRule`, `AlgebraicRule` | the rules of the model |
| `Event` | apply assignments when a trigger fires, with optional priority and delay |
| `Function` | a function definition |
| `Constraint` | a constraint on the state of the model |
| `Objective`, `FluxObjective`, `GeneProduct` | the [fbc](fbc.md) elements |
| `Submodel`, `Port`, `ReplacedElement`, `ReplacedBy`, `Deletion` | the [comp](comp.md) elements |
| `Uncertainty`, `UncertParameter`, `UncertSpan` | the [distrib](distrib.md) elements |

For example, `Event("e1", trigger="time >= 10", assignments={"S1": 5.0})` sets `S1` to 5 when time reaches 10. Use `Trigger`, `EventAssignment`, `Priority` or `Delay` objects to attach metadata to individual parts of an event.

Elements inherit common fields from `Sbase`, including `sid`, `name`, `metaId`, `sboTerm`, `notes`, `annotations`, `port`, `uncertainties` and `keyValuePairs`.

## Reactions

An equation string describes the participants in a reaction. Here are six ways to write one.

```python
Reaction("R1", equation="2 glc + atp -> g6p + adp")  # stoichiometries
Reaction("R2", equation="glc <-> g6p")  # reversible, `->` is irreversible
Reaction("R3", equation="glc -> g6p [enzyme]")  # modifiers in brackets
Reaction("R4", equation="fS glc -> g6p")  # variable stoichiometry
Reaction("R5", equation="=> cit")  # no reactants
Reaction("R6", equation="acoa =>")  # no products
```

Use a `KineticLaw` for a reaction with local parameters. For simple rates, pass a math string or a `(math, unit)` tuple as `formula`. Both forms become a `KineticLaw`. The tuple also supplies the rate unit for [unit checks](units.md#unit-consistency). See [reaction equations](api/reaction_equation.md) for all supported arrow and coefficient formats.

### Give a reactant its own metadata

Sometimes you want to describe how a species participates in one reaction. For example, a note on a reactant can explain why the reaction consumes two molecules. Attach that note to the `SpeciesReference` so it stays with this reaction even if you reuse the species elsewhere.

```python
from sbmlutils.factory import ReactionEquation, SpeciesReference

equation = ReactionEquation(
    reactants=[SpeciesReference("A", 2.0, notes="Two monomers form one dimer.")],
    products=[SpeciesReference("A2", 1.0)],
    reversible=False,
)
print(equation.to_string())  # 2.0 A => A2
```

## Packages

The factory detects packages from the model and its embedded definitions. For example, gene products, objectives and key-value pairs activate fbc. Uncertainties activate distrib. Ports, submodels and replacements activate comp.

Set `packages` to choose a version or declare a package before adding its content, for example when calling `sbmlutils.factory.comp.create_ports` on the written document.

```python
from sbmlutils.factory import Model, Package

model = Model(
    sid="example", packages=[Package.COMP_V1, Package.FBC_V3, Package.DISTRIB_V1]
)
```

| Package | Guide |
| --- | --- |
| `Package.COMP_V1` | [Model composition](comp.md) |
| `Package.FBC_V2`, `Package.FBC_V3` | [Flux balance constraints](fbc.md) |
| `Package.DISTRIB_V1` | [Distributions and uncertainties](distrib.md) |

Assign [layouts](packages/layout.md) to `model.layouts` to activate the layout package automatically.

## Several models at once

To split a large model across Python files, pass the definitions together to `create_model`. It merges them before writing a single SBML file.

```python
from pathlib import Path

from sbmlutils.factory import Compartment, Model, Species, create_model

space = Model("space", compartments=[Compartment("cell", value=1.0)])
contents = Model(
    "contents",
    species=[Species("S", compartment="cell", initialConcentration=1.0)],
)
create_model(model=[space, contents], filepath=Path("model.xml"))
```

`create_model` calls `Model.merge_definitions` to concatenate element lists and deduplicate units and creators. For scalar fields, the last model that sets a value wins. An omitted value leaves the earlier value in place. This applies to each dimension of `ModelUnits` separately. You can override `strict=True` with `strict=False`, or clear an inherited field on the merged definition by assigning `None` to it.

If two definitions use the same unit ID, their factors must agree after accounting for order and decimal scale. For example, defining `tick` as a second in one model and a minute in another raises `ValueError` before writing. Give the units distinct IDs and update the references in their respective models.

Call `Model.merge_definitions` directly to inspect the combined definition before writing. Its original name, `Model.merge_models`, remains available. To combine existing files as submodels, use [`merge_sbml_files`](comp.md#merging-models).

## Examples

Browse [example models](examples.md) by task. To run these examples from the source checkout, install the example dependencies first.

```bash
uv sync --extra examples
python -m examples.species
python -m examples.tutorial.minimal_model
```
