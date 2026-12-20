"""Generate a linear chain of reactions by adding one step at a time."""

from pathlib import Path

from examples import templates
from sbmlutils.factory import *

n_chain = 20
model = Model(
    sid="linear_chain",
    units={"per_s": "1/second"},
    model_units=ModelUnits(
        time=Units.second,
        substance=Units.mole,
        extent=Units.mole,
        volume=Units.litre,
    ),
    notes="""
    # Linear chain
    Programmatic creation of a linear chain.
    """
    + templates.terms_of_use,
    creators=templates.creators,
)
cell = model.add(Compartment("cell", 1.0, Units.litre))
model.add(Species("S1", cell, initialConcentration=10.0))
for k in range(1, n_chain + 1):
    model.add(
        Species(f"S{k + 1}", cell, initialConcentration=0.0, name=f"Species {k + 1}"),
        Parameter(f"k{k}", 0.1, model.units.per_s, name=f"rate constant {k}"),
        Reaction(f"J{k}", f"S{k} -> S{k + 1}", formula=f"k{k} * S{k} * cell"),
    )

if __name__ == "__main__":
    from sbmlutils import log

    log.enable_rich_logging()

    create_model(
        model=model,
        filepath=Path.cwd() / f"{model.sid}.xml",
    )
