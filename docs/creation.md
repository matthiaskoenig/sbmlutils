# Model creation

A model is a python object. `Model` holds the elements of the model - compartments, species, parameters, reactions, rules, events - and `create_model` turns that definition into an SBML file.

## The model definition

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

`create_model` returns a `FactoryResult` with the `sbml_path` it wrote and the created `Model`. It validates the model by default, see [Validation](validation.md). The steps it runs, and what to tune for a large model, are drawn in [How it works](architecture.md#creating-a-model).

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

The elements can be passed to the constructor or assigned afterwards, which is useful when they are built programmatically:

```python
model.species += [
    Species(
        f"s{k}", initialConcentration=0.0, compartment="cell", substanceUnit=U.mmole
    )
    for k in range(10)
]
```

`objects=[...]` accepts elements of any kind in one list; they are sorted into the right collection by their type.

## The elements

| element | what it is |
| --- | --- |
| `Compartment` | a compartment, `value` is its size |
| `Species` | a species, given as `initialConcentration` or `initialAmount` |
| `Parameter` | a parameter, `value` is a number or a formula |
| `Reaction` | a reaction, with an `equation` and a rate `formula` |
| `InitialAssignment` | the initial value of a symbol as a formula |
| `AssignmentRule`, `RateRule`, `AlgebraicRule` | the rules of the model |
| `Event` | a discrete event with a trigger, assignments and an optional priority and delay, given as formulas, e.g. `Event("e1", trigger="time >= 10", assignments={"S1": 5.0})`; a `Trigger`, `EventAssignment`, `Priority` or `Delay` gives each of them its own metadata |
| `Function` | a function definition |
| `Constraint` | a constraint on the state of the model |
| `Objective`, `FluxObjective`, `GeneProduct` | the [fbc](fbc.md) elements |
| `Submodel`, `Port`, `ReplacedElement`, `ReplacedBy`, `Deletion` | the [comp](comp.md) elements |
| `Uncertainty`, `UncertParameter`, `UncertSpan` | the [distrib](distrib.md) elements |

Every element is an `Sbase` and accepts the attributes every SBML element has: `sid`, `name`, `metaId`, `sboTerm`, `notes`, `annotations`, `port`, `uncertainties` and `keyValuePairs`.

## Reactions

The stoichiometry of a reaction is written as an equation string, which is parsed by `sbmlutils.reaction_equation`:

```python
Reaction("R1", equation="2 glc + atp -> g6p + adp")  # stoichiometries
Reaction("R2", equation="glc <-> g6p")  # reversible, `->` is irreversible
Reaction("R3", equation="glc -> g6p [enzyme]")  # modifiers in brackets
Reaction("R4", equation="fS glc -> g6p")  # variable stoichiometry
Reaction("R5", equation="=> cit")  # no reactants
Reaction("R6", equation="acoa =>")  # no products
```

Use a `KineticLaw` for a reaction with local parameters. For simple rates, pass a math string or a `(math, unit)` tuple as `formula`. Both forms become a `KineticLaw`. The tuple also supplies the rate unit for [unit checks](units.md#unit-consistency). The full grammar of the equations is documented in `sbmlutils.reaction_equation`.

## Packages

SBML packages are activated on the model and their elements are then available:

```python
from sbmlutils.factory import Model, Package

model = Model(
    sid="example", packages=[Package.COMP_V1, Package.FBC_V3, Package.DISTRIB_V1]
)
```

| package | guide |
| --- | --- |
| `Package.COMP_V1` | [Model composition](comp.md) |
| `Package.FBC_V2`, `Package.FBC_V3` | [Flux balance constraints](fbc.md) |
| `Package.DISTRIB_V1` | [Distributions and uncertainties](distrib.md) |

A model also declares what its content needs: gene products, an objective or key value pairs declare fbc, an uncertainty declares distrib, and a port, a submodel or a replacement declares comp, in the main model as well as in a model definition. `packages` states the version to use and declares a package for content which is only added later, e.g. by `sbmlutils.factory.comp.create_ports` on the written document.

The layout package needs no entry in `packages`: assigning `model.layouts` with the objects of `sbmlutils.factory.layout` activates it.

## Several models at once

`create_model` accepts an iterable of models, which are merged into one before the file is written. This keeps a large model in several files:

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

`create_model` calls `Model.merge_definitions` to concatenate element lists and deduplicate units and creators. For scalar fields, the last model that sets a value wins. Call `Model.merge_definitions` directly to inspect the combined definition before writing. Its original name, `Model.merge_models`, remains available. To combine existing files as submodels, use [`merge_sbml_files`](comp.md#merging-models).

## Examples

Browse the [example models](examples.md) by task, or run the following modules from the checkout after installing the example dependencies.

```bash
python -m examples.species
python -m examples.tutorial.minimal_model
```

The example scripts live in the source checkout. Run `uv sync --extra examples` before using them.
