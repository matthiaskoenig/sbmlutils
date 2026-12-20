# Browser scratchpad

[Open the scratchpad](index.md#try-sbmlutils) to run Python and inspect SBML without installing anything. The first run downloads Python, sbmlutils and their browser dependencies. Later runs reuse the same worker until you stop it or leave the page.

## Build and inspect

1. Choose **Decay**. Change the value of `k` from `0.1` to `0.25` and select **Run** or press Ctrl+Enter (Command+Enter on macOS).
2. In **Model**, inspect the rate law, parameter value and libSBML validation summary. Choose **All validation findings** when present to read individual messages. Try **Minimal model** to see how strict unit checks report undeclared units. Compare with **Reaction with units**.
3. Choose **SBML** to inspect the XML. **Save SBML** downloads `model.xml`. Use **Console** to see output from statements such as `print(model["k"].value)`.

Each run starts with a fresh Python namespace. Assign a factory `Model` or a libSBML `SBMLDocument` to `model`. You can switch between examples without losing edits while the page is open. **Reset** restores the selected definition. **Stop** terminates the worker, including a long-running loop.

## Open a file

Choose **Open SBML** to inspect a local, standalone UTF-8 XML document up to 5 MiB. The scratchpad reads the file as data. It attempts strict conversion of Level 1 and 2 inputs to Level 3 Version 2 and reports conversion failures. Keep your original and [check the conversion](io.md#convert-legacy-models-to-level-3). External comp files and XML document type declarations are disabled. Flatten multi-file models locally before opening them.

The editor receives a fresh copy as `uploaded` on every run. Make changes to the libSBML document directly to preserve package data.

```python
model = uploaded
model.getModel().setName("Revised model")
```

The supplied examples and the file viewer run entirely in your browser. Only run Python you trust. Code you enter can make network requests. Reloading the page discards edits and uploads.

## Run offline

[Download the Pyodide bundle](https://matthiaskoenig.github.io/sbmlutils/playground/sbmlutils-pyodide.zip) and unzip it into a new directory. From that directory, start a local static server.

```bash
python -m http.server 8000 --bind 127.0.0.1
```

Open `http://127.0.0.1:8000/` in a browser. The archive includes the Python runtime, wheels and example definitions. The local server only serves files. You can disconnect from the network and continue editing and validating models.

## Use the runtime on another page

The documentation publishes a [Pyodide runtime manifest](https://matthiaskoenig.github.io/sbmlutils/playground/runtime.json) alongside the examples. The bundle pairs Pyodide 314.0.8 with the matching CPython 3.14 WebAssembly wheel of python-libsbml and the universal Python wheel built from the same sbmlutils checkout as the documentation. Import the loader from a JavaScript module, preferably in a dedicated web worker.

```javascript
import { loadSBMLUtils } from "https://matthiaskoenig.github.io/sbmlutils/playground/runtime.mjs";

const py = await loadSBMLUtils();
const xml = py.runPython(`
from sbmlutils.factory import Model, Parameter
model = Model("demo")
model.add(Parameter("k", 1.0))
model.get_sbml()
`);
```

The browser uses libSBML for construction, reading, writing and validation. The bundle targets these workflows. Native Rust acceleration, Antimony conversion, online annotation lookups, spreadsheet import, simulation and external report tools require a [local installation](installation.md).
