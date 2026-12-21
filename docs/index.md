![sbmlutils](images/brand/logo.svg#only-light){ .brand-lockup width="358" height="96" }
![sbmlutils](images/brand/logo-dark.svg#only-dark){ .brand-lockup width="358" height="96" }

# Python tools for SBML

Build, edit and validate [SBML](https://sbml.org/) models in Python. You can start with a reaction network you’ve sketched out, an SBML file from a colleague or one of the models included with the package.

[Create a model](creation.md){ .md-button .md-button--primary }
[Read an SBML file](io.md){ .md-button }

**Start with SBML Level 3.** sbmlutils is designed for Level 3 models. If you have a Level 1 or Level 2 file, [convert it to Level 3](io.md#convert-legacy-models-to-level-3) before editing, combining or exporting it. Keep the original file so you can compare results.

## Try sbmlutils

Change `k` from `0.1` to `0.25` and watch the model, SBML and console update as you edit. Open an example or your own file in **Full screen**. Use **Validation** to [choose which checks to run](playground.md#choose-validation-checks). [Pyodide](pyodide.md) runs Python in your browser and loads Python and the Rust engine on first use. Press Ctrl+Space for completion.

<sbml-scratchpad>
  <noscript>Enable JavaScript to run the examples in your browser.</noscript>
</sbml-scratchpad>

[Scratchpad guide](playground.md) · [Pyodide support](pyodide.md) · [Inspect models in your terminal](validation.md#plot-and-inspect-a-model)

## Quickstart

Install the package in your Python environment. The [installation guide](installation.md) covers supported versions, uv and optional extras.

```bash
python -m pip install sbmlutils
```

Open the bundled galactose transport model and look up its transport reaction by SId.

```python
from pathlib import Path

from sbmlutils.factory import create_model
from sbmlutils.parser import sbml_to_model
from sbmlutils.resources import EXAMPLES_DIR

source = EXAMPLES_DIR / "annotation.xml"
model = sbml_to_model(source)
equation = model.reaction.e__GLUT2_GAL.equation
print(equation.to_string())
```

You should see `e__gal <=> c__gal`. The double arrow means galactose can move in either direction between the two compartments.

Use `model["e__GLUT2_GAL"]` for the same object. See [model creation](creation.md#the-model-definition) for `model.add(...)` and [defining units](units.md#defining-units) for compact unit declarations.

Give the model a name and save a copy in your working directory.

```python
model.name = "Galactose transport"
output = Path("galactose.xml")
result = create_model(model, filepath=output)
report = result.validation
print(report.backend, report.error_count)
```

`create_model` checks the saved file. For this example the last line reads `rust 0`. That means the Rust checks found no errors. See [validation](validation.md) for what they cover and how to request a full libSBML check.

## Where to go next { #from-a-model-to-a-result }

| I want to… | Start here |
| --- | --- |
| Define a reaction and its rate law | [Create a model](creation.md) and [choose units](units.md) |
| Track who built the model and where the data came from | [Annotations and model history](annotations.md) and [notes](notes.md) |
| Combine models or describe uncertainty | [Composition](packages/comp.md) and [distributions](packages/distrib.md) |
| Set flux bounds or organize model elements | [Flux constraints](packages/fbc.md), [groups](packages/groups.md) and [layout](packages/layout.md) |
| Share a model with a colleague | [HTML reports](reports.md), [equations and code](ode.md) and [COMBINE archives](omex.md) |
| Find a working example or look up a function | [Example models](examples.md) and [API reference](api/index.md) |

## How to cite

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.597149.svg)](https://doi.org/10.5281/zenodo.597149)

If you use `sbmlutils` please cite the archived software on [Zenodo](https://doi.org/10.5281/zenodo.597149):

> König, M. (2026). *sbmlutils: Python utilities for SBML* (Version 0.30.1) [Computer software]. Zenodo. https://doi.org/10.5281/zenodo.25476020

```bibtex
@software{konig_sbmlutils,
  author    = {König, Matthias},
  title     = {sbmlutils: Python utilities for SBML},
  year      = {2026},
  month     = dec,
  version   = {0.30.1},
  publisher = {Zenodo},
  doi       = {10.5281/zenodo.25476020},
  url       = {https://doi.org/10.5281/zenodo.25476020},
}
```

## License

- Source Code: [MIT](https://opensource.org/license/MIT)
- Documentation: [CC BY-SA 4.0](http://creativecommons.org/licenses/by-sa/4.0/)

## Funding

Matthias König is supported by the German Research Foundation (DFG) within the Research Unit Programme FOR 5151 "QuaLiPerF (Quantifying Liver Perfusion-Function Relationship in Complex Resection - A Systems Medicine Approach)" by grant number 436883643 and by grant number 465194077 (Priority Programme SPP 2311, Subproject SimLivA).

Matthias König was supported by the Federal Ministry of Education and Research (BMBF, Germany) within the research network Systems Medicine of the Liver (**LiSyM**, grant number 031L0054). SBML4Humans was funded as part of [Google Summer of Code 2021](https://summerofcode.withgoogle.com/). Matthias König has received funding from the EOSCsecretariat.eu which has received funding from the European Union's Horizon Programme call H2020-INFRAEOSC-05-2018-2019, grant Agreement number 831644.
