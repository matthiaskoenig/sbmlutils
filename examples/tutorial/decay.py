"""First-order decay in a single cell."""

from sbmlutils.factory import *

model = Model(
    "decay",
    units={"per_s": "1/second"},
    model_units=ModelUnits(
        time=Units.second,
        substance=Units.mole,
        extent=Units.mole,
        volume=Units.litre,
    ),
)
cell = model.add(Compartment("cell", 1.0, Units.litre))
model.add(
    Species("A", cell, initialAmount=1.0, hasOnlySubstanceUnits=True),
    Parameter("k", 0.1, model.units.per_s),
    Reaction("loss", "A ->", formula="k * A"),
)

if __name__ == "__main__":
    model.plot()
