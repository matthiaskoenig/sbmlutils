# Interactive HTML reports

Use `create_report` to explore a model in your browser. [SBML4Humans](https://github.com/matthiaskoenig/sbml4humans) bundles the model, viewer and analysis tools into one HTML file. No web server is required.

When migrating from the former report package, import `create_report` from `sbmlutils.io` and `udef_to_string` from `sbmlutils.factory`.

```mermaid
flowchart TD
    S[("SBML file")] --> H["create_report"]
    A[("COMBINE archive")] --> H
    H -->|SBML4Humans| F[("Standalone HTML")]
    F --> V["Explore in a browser"]
    classDef model fill:#ccfbf1,stroke:#0f766e,stroke-width:2px,color:#134e4a
    classDef file fill:#e0f2fe,stroke:#0369a1,color:#0c4a6e
    class H model
    class S,A,F file
```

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
