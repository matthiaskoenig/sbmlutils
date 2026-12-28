# Installation

Use Python 3.12 through 3.15 on Linux, macOS or Windows. The standard [PyPI package](https://pypi.org/project/sbmlutils/) includes the Rust engine through `sbmlsim-core`, along with spreadsheet support, [ODE export](ode.md) and [HTML reports](reports.md).

To work entirely in your browser, [try the scratchpad](index.md#try-sbmlutils). It runs [sbmlutils with Pyodide](pyodide.md) and includes seven editable Python examples. An [offline ZIP](playground.md#run-offline) includes the same editor, WebAssembly runtime and wheels.

## With pip

```bash
python -m pip install sbmlutils
```

## With uv

In a [uv](https://docs.astral.sh/uv/) project, add the dependency to your project and lockfile.

```bash
uv add sbmlutils
```

For a standalone virtual environment, run `uv venv --python 3.14` followed by `uv pip install sbmlutils`.

## Check your installation

Run this in your Python environment. In a uv project, use `uv run python`.

```python
import sbmlutils

print(sbmlutils.__version__)
```

Try the [quickstart](index.md#quickstart) to open and edit a model that ships with the package.

## Extras

Starting with 0.30.0, the standard installation uses Rust for supported Level 3 models. Add only the integrations you use.

| Task | Installation |
| --- | --- |
| Build, parse, plot and check supported Level 3 models with Rust | `python -m pip install sbmlutils` |
| Compare with the libSBML validator, convert Level 1 or 2 inputs, or use the libSBML document API | `python -m pip install "sbmlutils[libsbml]"` |
| Convert Antimony files | `python -m pip install "sbmlutils[antimony]"` |
| Read annotation tables and spreadsheets | `python -m pip install "sbmlutils[tables]"` |
| Run all examples and reference tests | `uv sync --locked --extra dev` |

For supported Level 3 models use `sbml_to_model`, `model.get_sbml()`, `create_model` and `validate_sbml`. The [Rust profile](validation.md#rust-validation) reports partial coverage. Some package features and strict construction checks require the optional reference implementation. A missing backend raises an installation error when requested.

For the [examples](examples.md) that simulate a model or plot results, install the `examples` extra. It adds RoadRunner, NumPy and the `tables` extra. Figures are drawn by sbmlsim-core, which sbmlutils installs.

```bash
python -m pip install "sbmlutils[examples]"
```

## Development version

To try the latest changes on `develop`, choose the command for your environment.

```bash
python -m pip install git+https://github.com/matthiaskoenig/sbmlutils.git@develop
```

```bash
uv add "sbmlutils @ git+https://github.com/matthiaskoenig/sbmlutils.git@develop"
```

To run the tests or edit the documentation, follow the [contributor setup](development.md#setup-development-environment).

## Output and logging

When you write a file or check a model, sbmlutils prints a short summary. Use `quiet()` in batch jobs and print the results you need afterwards.

```python
from sbmlutils.console import console, quiet
from sbmlutils.io import validate_sbml
from sbmlutils.resources import EXAMPLES_DIR

with quiet():
    result = validate_sbml(EXAMPLES_DIR / "annotation.xml")

console.print(result)
```

Set `console.quiet = True` to silence the package console for the rest of the session. Warnings about missing information or lost content use Python’s `logging` module, so you can still see problems while the console is quiet.

```python
import logging

logging.basicConfig(level=logging.WARNING)
logging.getLogger("sbmlutils").setLevel(logging.ERROR)  # Show only errors.
```

For color-coded logs in an interactive session, call `sbmlutils.log.enable_rich_logging()` after importing `sbmlutils.log`. See [output and reporting](architecture.md#output-and-reporting) for how the library groups repeated findings.
