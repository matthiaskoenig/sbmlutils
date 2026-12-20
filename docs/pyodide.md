# Pyodide support

[Pyodide](https://pyodide.org/) runs CPython in a browser using WebAssembly. The [sbmlutils scratchpad](index.md#try-sbmlutils) runs your Python in a dedicated web worker. It uses the same factory API as a local installation. The page displays the Rich model summary, validation findings, generated SBML and console output.

[Try it live](index.md#try-sbmlutils){ .md-button .md-button--primary }
[Download for offline use](https://matthiaskoenig.github.io/sbmlutils/playground/sbmlutils-pyodide.zip){ .md-button }

## What works in the browser

| Task | Browser support |
| --- | --- |
| Build a model | Use `Model`, `model.add()`, units, SId lookup, Python loops and the [factory API](creation.md). |
| Read an SBML file | Use **Open SBML** for standalone UTF-8 XML up to 5 MiB. For Level 1 or 2, opt in to download the separate libSBML converter for Level 3 Version 2. [Check the result](io.md#convert-legacy-models-to-level-3) against the original. |
| Validate | Rust runs the default `ValidationOptions()` profile and reports its limits. Open **Validation** to [skip unit analysis or select individual checks](playground.md#choose-validation-checks). Both presets use the same Rust engine online and offline. |
| Inspect and save | The **Model** tab shows the reaction diagram and findings. Inspect **SBML**, then choose **Save SBML**. Use **Console** for `print()` output. |
| Work with comp | Use a self-contained document. The upload reader rejects external model references and XML document type declarations. [Flatten multi-file hierarchies](packages/comp.md) locally first. |

Use a [desktop installation](installation.md) for reference validation, Antimony, spreadsheet import, online annotation lookups, simulation and external reporting tools. The browser bundle includes the dependencies for model authoring and validation. Installing the desktop dependency set with `micropip` requires wheels that are unavailable for WebAssembly.

## Run a Python example

Paste this into the [scratchpad](index.md#try-sbmlutils). Change the initial amount and watch **Model** and **SBML** update. Select **Console** to see the parameter value printed by the last line.

```python
from sbmlutils.factory import (
    Compartment,
    Model,
    ModelUnits,
    Parameter,
    Reaction,
    Species,
    Units,
)

model = Model(
    "turnover",
    units={"per_s": "1/second"},
    model_units=ModelUnits(
        time=Units.second, substance=Units.mole, extent=Units.mole, volume=Units.litre
    ),
)
cell = model.add(Compartment("cell", 1.0, Units.litre))
model.add(
    Species("A", cell, initialAmount=2.0, hasOnlySubstanceUnits=True),
    Parameter("k", 0.1, model.units.per_s),
    Reaction("loss", "A ->", formula="k * A"),
)
print(model["k"].value)
```

Each execution gets a fresh Python namespace. Leave a factory `Model` or an immutable snapshot from `sbmlutils.native.open_document` in the variable `model`. When you [open a file](playground.md#open-a-file), the variable `uploaded` holds a fresh copy of the input document for each run. **Live** executes edits automatically. Only enter trusted code. The built-in examples process models locally, but Python you add can make network requests. Save your results before leaving the page.

## Embed the runtime

The [runtime manifest](https://matthiaskoenig.github.io/sbmlutils/playground/runtime.json) records the source commit, Pyodide version and wheel filenames used by the documentation build. This build uses Python 3.15 through the Pyodide 315.0.0a3 preview, the [sbmlutils-core 0.4.0 WebAssembly engine](https://github.com/matthiaskoenig/sbmlsim-core/releases/tag/sbmlutils-core-v0.4.0) and a universal sbmlutils wheel built from the same checkout as the documentation. The WebAssembly bridge uses the same XML and definition operations as the desktop Rust API. Browser snapshots retain XML and reparse it on demand. The standard wheel set and offline archive exclude libSBML. The optional legacy converter is verified against the wheel digest in the manifest before loading. The hosted build follows `develop`. For a reproducible deployment, keep a copy of the [offline bundle](playground.md#run-offline) and its manifest together.

Use the loader in a JavaScript module. For an application, put the module in a dedicated worker to keep the interface responsive. Load the runtime once and reuse it.

```javascript
import { loadSBMLUtils } from "https://matthiaskoenig.github.io/sbmlutils/playground/runtime.mjs";

const py = await loadSBMLUtils();
const xml = py.runPython(`
from sbmlutils.factory import Model, Parameter
model = Model("demo")
model.add(Parameter("k", 1.0))
model.get_sbml()
`);
console.log(xml);
```

For offline use, serve the unzipped folder over HTTP and import `./runtime.mjs` from a module beside it. Keep the wheels, WebAssembly binary and standard library together. Your server must serve `.mjs` as JavaScript and `.wasm` as `application/wasm`. The [build instructions](development.md#documentation) include the Chrome tests for the editor and runtime.
