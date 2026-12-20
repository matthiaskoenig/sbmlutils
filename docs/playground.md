# Browser scratchpad

[Open the scratchpad](index.md#try-sbmlutils) to run Python and inspect SBML without installing anything. The [Pyodide runtime](pyodide.md) loads Python and the Rust engine on first use. Later runs reuse the same worker until you stop it or leave the page.

## Build and inspect

1. Choose **Decay**. Change the value of `k` from `0.1` to `0.25` in the highlighted Python editor. With **Live** enabled, the scratchpad runs the code about half a second after you stop typing.
2. In **Model**, inspect the rate law, parameter value and Rust validation summary. Choose **All validation findings** when present to read individual messages. Try **Minimal model** to see how strict unit checks report undeclared units. Compare with **Reaction with units**.
3. Choose **SBML** to inspect the XML. **Save SBML** downloads `model.xml`. Use **Console** to see output from statements such as `print(model["k"].value)`.

Use **Full screen** to keep Python and output side by side. On small screens the output sits below the editor. Press Escape or choose **Exit full screen** to return. You can stay on **Model**, **SBML** or **Console** as you edit. All three refresh together, and only the latest edit can replace the displayed result.

To run code manually, switch off **Live** and use **Run** or Ctrl+Enter (Command+Enter on macOS). Pause live execution before pasting code you need to review. If the editor shows an error, fix the code and run it again. Saving stays disabled until the current code produces SBML.

Each run starts with a fresh Python namespace. Assign a factory `Model` or a Rust document snapshot to `model`. You can switch between examples without losing edits while the page is open. **Reset** restores the selected definition. **Stop** terminates the worker, including a long-running loop.

Press **Ctrl+Space** to complete a factory name or an SId from the last successful run. In **Decay**, type `model.reaction.` to see `loss` or `model.parameter.` to find `k`. In **Repressilator**, the short import creates a fresh model on each run. Try adding `model.parameter.n.value = 3`.

**Model** uses different colors for compartments, species, parameters and reactions. They carry over into rate laws. The × symbol marks errors and a triangle marks warnings. **SBML** shows indented, highlighted XML. The download keeps the original serialization. If Python fails, the traceback highlights the source line and exception.

## Choose validation checks

Open **Validation** to choose the Rust checks for your model. **Full** enables all checks by default. **Fast** skips unit analysis. You can also select individual checks for identifiers, MathML, units, SBO terms, internal and general consistency, overdetermined models, modeling practice, additional specification rules and the flattened model in a comp document.

Try **Minimal model**, choose **Fast** and select **Apply**. The unit errors disappear. **Model** lists units among the skipped checks. Rust reports **partial** even with all options selected because its coverage has limits. Switch back to **Full** to see the missing unit declarations again. For an independent comparison, save the file and run [reference validation](validation.md#choose-a-validation-profile) locally with the libSBML extra.

**Apply** rechecks the current SBML without running your Python again. With **Live** paused, pending edits wait for **Run**. Your selection stays in effect across examples, uploads and **Reset** until you reload the page. Errors from reading a file can still appear when checks are disabled.

## Open a file

Choose **Open SBML** to inspect a local, standalone UTF-8 XML document up to 5 MiB. The scratchpad reads the file as data. For Level 1 and 2 inputs, choose **Load libSBML and convert to Level 3**. This optional download needs a network connection. It converts a copy to Level 3 Version 2 locally using strict checks. Keep your original and [check the conversion](io.md#convert-legacy-models-to-level-3). External comp files and XML document type declarations are disabled. Flatten multi-file models locally before opening them.

The editor receives a fresh copy as `uploaded` on every run. Use the immutable snapshot directly to preserve the input XML. To edit a parameter named `k`, try the following after uploading the saved **Decay** example.

```python
model = uploaded.edit([{"op": "set_name", "id": "k", "name": "Rate"}])
```

The supplied examples and the file viewer run entirely in your browser. Only run Python you trust. Code you enter can make network requests. Reloading the page discards edits and uploads.

## Run offline

[Download the Pyodide bundle](https://matthiaskoenig.github.io/sbmlutils/playground/sbmlutils-pyodide.zip) and unzip it into a new directory. From that directory, start a local static server.

```bash
python -m http.server 8000 --bind 127.0.0.1
```

Open `http://127.0.0.1:8000/` in a browser. The archive includes the Python runtime, wheels and example definitions. The local server only serves files. You can disconnect from the network and continue editing and validating models.
