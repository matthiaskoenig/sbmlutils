# ODE export

Use `export_ode` to write the equations of a kinetic model as a document or executable code. [sbmlsim-core](https://matthiaskoenig.github.io/sbmlsim-core/odes/) reads the original SBML and generates the output. The function returns the path it wrote.

```python
from sbmlutils.io import export_ode
from sbmlutils.resources import EXAMPLES_DIR

source = EXAMPLES_DIR / "minimal_model.xml"
equations = export_ode(source, "equations.md")
program = export_ode(source, "kinetics.py")
```

For the reaction `S1 -> S2`, the same rate `k1 * S1` enters the two amount derivatives with opposite signs. Compare the rate in the Markdown document with the generated Python function.

```mermaid
flowchart LR
    A(["S1"]) --> J["J0 = k1 × S1"]
    J --> B(["S2"])
    J -.-> L["dS1/dt = −J0"]
    J -.-> R["dS2/dt = +J0"]
    classDef rate fill:#ccfbf1,stroke:#0f766e,color:#134e4a
    class J rate
```

## Choose a format

The output suffix usually selects the format. Pass `fmt` to override it, for example `export_ode(source, "solver.py", fmt="diffrax")`.

| Goal | Format names |
| --- | --- |
| Review or publish equations | `markdown`, `latex`, `typst` |
| Generate executable source | `python`, `diffrax`, `julia`, `r` |

Pass a trusted file path when the model refers to local files. For standalone SBML in memory, pass XML text or bytes. The backend reports unsupported model features. A [flux balance model](packages/fbc.md) with bounds alone has no kinetic rate law to export.

## Export during model creation

Set `create_markdown=True` in [`create_model`](creation.md) to write the equations next to the SBML file. The returned `FactoryResult.markdown_path` points to the document. For custom rendering options or several exports from one parsed model, use `sbmlsim_core.OdeSystem` directly.
