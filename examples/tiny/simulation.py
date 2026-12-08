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

import logging
from pathlib import Path

import pandas as pd
import roadrunner
from matplotlib import pyplot as plt
from matplotlib.pyplot import Figure

from examples.tiny import tiny

logger = logging.getLogger(__name__)


def tiny_simulation(output_dir: Path) -> Figure:
    """Create the tiny model and simulate it.

    Args:
        output_dir: directory the model is written to

    Returns:
        The figure with the species and reaction time courses, nothing is
        shown, so that the example does not open a window when it runs
        unattended.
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

    f, (ax1, ax2) = plt.subplots(nrows=1, ncols=2)
    ax1.set_title("SBML species")
    ax1.plot(df.time, df["[glc]"])
    ax1.plot(df.time, df["[g6p]"])
    ax1.plot(df.time, df["[atp]"])
    ax1.plot(df.time, df["[adp]"])
    ax1.plot(df.time, df["a_sum"], color="grey", linestyle="--", label="[atp]+[adp]")
    ax1.set_ylabel("concentration [mmole/litre]=[mM]")

    ax2.set_title("SBML reactions")
    ax2.plot(df.time, 1e6 * df.GK)
    ax2.plot(df.time, 1e6 * df.ATPPROD)
    ax2.set_ylabel("reaction rate 1E-6[mmole/s]")

    for ax in (ax1, ax2):
        ax.legend()
        ax.set_xlabel("time [s]")

    return f


if __name__ == "__main__":
    from sbmlutils import log

    log.enable_rich_logging()

    output = Path.cwd()
    figure = tiny_simulation(output_dir=output)
    figure_path = output / f"{tiny.model.sid}_roadrunner.png"
    figure.savefig(figure_path, bbox_inches="tight")
    logger.info("Figure written to '%s'", figure_path)
