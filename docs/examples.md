# Example models

Choose an example by the task you want to perform. Each source link opens the Python definition in [`examples/`](https://github.com/matthiaskoenig/sbmlutils/tree/develop/examples). The scripts run from a source checkout. The installed library also includes [ready-to-read SBML files](#explore-a-model-without-a-checkout).

[Run the examples in your browser](index.md#try-sbmlutils) with Pyodide. Start with **Decay** for a complete model with units or select **Linear chain** and edit `n_chain` to generate a network of a different size. **Repressilator** imports a [Level 3 definition](https://github.com/matthiaskoenig/sbmlutils/blob/develop/examples/repressilator.py). Add `model.parameter.n.value = 3` below the call to change the Hill coefficient.

## Explore a model without a checkout

```python
from sbmlutils.io import create_report
from sbmlutils.parser import sbml_to_model
from sbmlutils.resources import EXAMPLES_DIR

source = EXAMPLES_DIR / "minimal_model.xml"
model = sbml_to_model(source)
print(model.reaction.J0.equation.to_string())
create_report(source, "minimal_model.html")
```

The reaction reads `S1 => S2`. Open the HTML file to inspect the reaction and its kinetic law.

## Edit a model by SId

Read the same example as an editable factory model. Use `model.add` for new elements and select existing ones by their IDs. This adds a second reaction and changes the rate constant of the first.

```python
from pathlib import Path

from sbmlutils.factory import Parameter, Reaction, ValidationOptions, create_model
from sbmlutils.parser import sbml_to_model
from sbmlutils.resources import EXAMPLES_DIR

model = sbml_to_model(EXAMPLES_DIR / "minimal_model.xml")
model.parameter.k1.value = 0.2
model.add(Parameter("k2", 0.05), Reaction("J1", "S2 -> S1", formula="k2 * S2"))
assert model["J1"] is model.reaction.J1
create_model(
    model,
    Path("two_reactions.xml"),
    validation_options=ValidationOptions(units_consistency=False),
    raise_on_error=True,
)
```

The minimal model omits units, so this example disables unit checks. For a model with units, see [unit declarations](units.md#defining-units). The [creation guide](creation.md#look-up-elements-by-sid) covers dynamic additions, duplicate IDs and completion.

## Run the tutorials

From the repository root, install the example dependencies once. Run each module from the same directory. Scripts write their output into the working directory.

```bash
uv sync --extra examples
uv run --extra examples python -m examples.tutorial.minimal_model
uv run --extra examples python -m examples.tutorial.minimal_model_comp
```

The minimal model script writes `minimal_model.xml`. The composition script rebuilds this file, reuses it five times in `minimal_model_comp.xml` and writes `minimal_model_comp_flat.xml`. Compare the [ports and replacements](comp.md#ports) with the reactions in the flat model.

| Learn to | Source |
| --- | --- |
| Define a compartment, species, parameter and reaction | [Minimal model](https://github.com/matthiaskoenig/sbmlutils/blob/develop/examples/tutorial/minimal_model.py) |
| Add a source reaction to an existing definition | [Model composition](https://github.com/matthiaskoenig/sbmlutils/blob/develop/examples/tutorial/model_composition.py) |
| Connect compartments through transport reactions | [Coupled cells](https://github.com/matthiaskoenig/sbmlutils/blob/develop/examples/tutorial/minimal_model_comp.py) |
| Generate a chain of reactions in a loop | [Linear chain](https://github.com/matthiaskoenig/sbmlutils/blob/develop/examples/tutorial/linear_chain.py) |
| Set initial values and assignment rules | [Assignments](https://github.com/matthiaskoenig/sbmlutils/blob/develop/examples/assignment.py) |
| Declare units once and reuse them | [Unit definitions](https://github.com/matthiaskoenig/sbmlutils/blob/develop/examples/unit_definitions.py) |
| Check kinetic law units | [Reaction with units](https://github.com/matthiaskoenig/sbmlutils/blob/develop/examples/reaction_with_units.py) |
| Apply metadata from a spreadsheet | [Annotation tutorial](https://github.com/matthiaskoenig/sbmlutils/blob/develop/examples/tutorial/minimal_model_annotations.py) |

## Work with packages and files

| Task | Source | Guide |
| --- | --- | --- |
| Define flux bounds, genes and an objective | [FBC version 2](https://github.com/matthiaskoenig/sbmlutils/blob/develop/examples/fbc/fbc_v2.py) | [Flux constraints](packages/fbc.md) |
| Constrain a combination of fluxes | [User-defined constraints](https://github.com/matthiaskoenig/sbmlutils/blob/develop/examples/fbc/fbc_userdefinedconstraints.py) | [FBC version 3](fbc.md) |
| Attach uncertainty to model quantities | [Uncertainties](https://github.com/matthiaskoenig/sbmlutils/blob/develop/examples/distrib/distrib_uncertainties.py) | [Distributions](packages/distrib.md) |
| Combine files as submodels | [Merge models](https://github.com/matthiaskoenig/sbmlutils/blob/develop/examples/merge_models/merge_models.py) | [Merging files](comp.md#merging-models) |
| Bundle hierarchical and flat SBML | [OMEX archive](https://github.com/matthiaskoenig/sbmlutils/blob/develop/examples/combine_archive/omex_models.py) | [COMBINE archives](omex.md) |

## Study complete models

- **[Demo network](https://github.com/matthiaskoenig/sbmlutils/blob/develop/examples/demo/demo.py)** writes annotated and unannotated versions of the same kinetic model. Compare their metadata.
- **[Tiny](https://github.com/matthiaskoenig/sbmlutils/blob/develop/examples/tiny/tiny.py)** combines kinetics, flux bounds and [diagram geometry](packages/layout.md). Its [simulation](https://github.com/matthiaskoenig/sbmlutils/blob/develop/examples/tiny/simulation.py) plots species and reaction time courses with RoadRunner and the figure renderer of sbmlsim-core.
- **[Dalla Man](https://github.com/matthiaskoenig/sbmlutils/blob/develop/examples/dallaman/dallaman.py)** models the glucose and insulin response after a meal. Follow the units through the rate rules.
- **[Indocyanine green](https://github.com/matthiaskoenig/sbmlutils/blob/develop/examples/icg/factory.py)** combines liver and whole-body models. Compare the hierarchical and flattened files in `icg_model.omex`.

```bash
uv run --extra examples python -m examples.tiny.simulation
uv run --extra examples python -m examples.icg.factory
```

The simulation saves `tiny_example_roadrunner.png`. Open the archive with [`create_report`](reports.md) to explore its models.
