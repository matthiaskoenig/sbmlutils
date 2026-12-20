# Interactive HTML reports

Use `create_report` to explore a model in your browser. [SBML4Humans](https://github.com/matthiaskoenig/sbml4humans) bundles the model, viewer and analysis tools into one HTML file. No web server is required.

When migrating from the former report package, import `create_report` from `sbmlutils.io` and `udef_to_string` from `sbmlutils.factory`.

## Inspect a model

This example uses an SBML file included with `sbmlutils`. Run it in a writable directory.

```python
from pathlib import Path

from sbmlutils.io import create_report
from sbmlutils.resources import EXAMPLES_DIR

html = create_report(EXAMPLES_DIR / "minimal_model.xml", Path("model.html"))
print(html.resolve())
```

Open `model.html` and inspect reaction `J0`. Follow its references to the reactant `S1` and product `S2`, then compare the kinetic law with the parameter `k1`.

If you omit the output path, the report goes next to the input file with the suffix `.html`. When building a model, pass `create_report=True` to [`create_model`](creation.md) and read `result.report_path`.

## Watch a model while editing

In a local Python session or notebook, use `model.watch()` to open a live SBML4Humans report. Run the edits one at a time and inspect the parameter table after each change.

```python
from sbmlutils.factory import Model, Parameter

model = Model(sid="experiment")
model.add(Parameter("k", 1.0))
viewer = model.watch()

model.parameter.k.value = 2.0
model.add(Parameter("dose", 5.0))
model.parameters.pop()

viewer.close()
```

The visible tab checks the in-memory definition about once per second. A change to the serialized SBML reloads the report and resets the view. If an edit cannot be serialized, the tab shows the error above the last report and retries automatically. Editing the report does not write back to Python.

The watcher uses the Rust writer for a self-contained Level 3 Version 2 model. It serves the report on a private loopback URL while Python is running. It needs a local Python process and cannot run inside the Pyodide scratchpad. Use `create_report` for a permanent copy or to supply external files.

In a script, keep the process alive until you finish inspecting the model. The context manager stops the server on exit. Use `open_browser=False` to choose a browser yourself.

```python
with model.watch(open_browser=False) as viewer:
    print(viewer.url)
    input("Press Enter to stop watching.")
```

## Include external models

A comp model can refer to files outside the main document. Supply these files explicitly or pass a [COMBINE archive](omex.md#reports-for-an-archive) that contains all of them.

```python
html = create_report(
    EXAMPLES_DIR / "minimal_model_comp.xml",
    "coupled_cells.html",
    companions=[EXAMPLES_DIR / "minimal_model.xml"],
)
```

!!! warning "Sharing a report"
    Anyone with the HTML file can recover the embedded model and its companion files. Review them before sharing. External annotation links may need network access.

For Python access to individual elements, use [`read_sbml`](io.md#reading). For executable equations or a printable document, see [ODE export](ode.md).
