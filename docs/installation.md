# Installation

Use Python 3.12 through 3.15 on Linux, macOS or Windows. The standard [PyPI package](https://pypi.org/project/sbmlutils/) includes the Rust engine through `sbmlsim-core`, along with libSBML, spreadsheet support, [ODE export](ode.md) and [HTML reports](reports.md).

To work entirely in your browser, [try the scratchpad](index.md#try-sbmlutils). It runs [sbmlutils with Pyodide](pyodide.md) and includes six editable Python examples. An [offline ZIP](playground.md#run-offline) includes the same editor, WebAssembly runtime and wheels.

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

For the [examples](examples.md) that simulate a model or plot results, install the `examples` extra. It adds RoadRunner and Matplotlib.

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
