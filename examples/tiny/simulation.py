"""Simulate the tiny model with roadrunner.

The model is created with `examples.tiny.tiny`.

Run it from the root of the repository:

```bash
python -m examples.tiny.simulation
```

The model and the figure are written into the current working directory. The
memote report of the model is created with

```bash
memote report snapshot --filename tiny_example_memote.html tiny_example.xml
```
"""

import json
import logging
from pathlib import Path

import pandas as pd
import roadrunner
import sbmlsim_core

from examples.tiny import tiny

logger = logging.getLogger(__name__)


def _curve(df: pd.DataFrame, column: str, scale: float = 1.0) -> dict:
    """Curve of one column of the time course over time."""
    return {
        "id": column,
        "kind": "curve",
        "label": column,
        "x": df["time"].tolist(),
        "y": (scale * df[column]).tolist(),
    }


def tiny_simulation(output_dir: Path) -> bytes:
    """Create the tiny model and simulate it.

    Args:
        output_dir: directory the model is written to

    Returns:
        The PNG of the figure with the species and reaction time courses. The
        figure is drawn by the renderer of sbmlsim-core, which opens no window.
    """
    sbml_path = tiny.create(output_dir=output_dir).sbml_path

    r = roadrunner.RoadRunner(str(sbml_path))
    model = r.model
    if model is None:
        raise ValueError(f"roadrunner loaded no model from '{sbml_path}'")
    r.timeCourseSelections = [
        "time",
        *model.getBoundarySpeciesIds(),
        *model.getFloatingSpeciesIds(),
        *model.getReactionIds(),
        *model.getGlobalParameterIds(),
    ]
    r.timeCourseSelections += [f"[{key}]" for key in model.getFloatingSpeciesIds()]
    s = r.simulate(0, 400, steps=400)
    df = pd.DataFrame(s, columns=s.colnames)

    a_sum = _curve(df, "a_sum")
    a_sum["label"] = "[atp]+[adp]"
    a_sum["style"] = {"color": "#808080", "line": {"type": "dashed", "width": 2}}
    time_axis = {"label": "time", "unit": "s"}
    spec = {
        "contract": sbmlsim_core.FIGURE_CONTRACT,
        "width": 900,
        "height": 360,
        "grid": {"rows": 1, "columns": 2},
        "plots": [
            {
                "id": "species",
                "row": 0,
                "column": 0,
                "title": "SBML species",
                "x": time_axis,
                "y": {"label": "concentration", "unit": "mmole/litre"},
                "elements": [
                    *(_curve(df, f"[{sid}]") for sid in ("glc", "g6p", "atp", "adp")),
                    a_sum,
                ],
            },
            {
                "id": "reactions",
                "row": 0,
                "column": 1,
                "title": "SBML reactions",
                "x": time_axis,
                "y": {"label": "reaction rate", "unit": "1E-6 mmole/s"},
                "elements": [_curve(df, rid, scale=1e6) for rid in ("GK", "ATPPROD")],
            },
        ],
    }
    return sbmlsim_core.render_png(json.dumps(spec, allow_nan=False))


if __name__ == "__main__":
    from sbmlutils import log

    log.enable_rich_logging()

    output = Path.cwd()
    figure_path = output / f"{tiny.model.sid}_roadrunner.png"
    figure_path.write_bytes(tiny_simulation(output_dir=output))
    logger.info("Figure written to '%s'", figure_path)
