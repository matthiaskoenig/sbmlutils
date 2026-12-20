"""Example creating minimal model.

This demonstrates just the very core SBML functionality.
"""

from pathlib import Path

from sbmlutils.factory import *
from sbmlutils.metadata import SBO
from sbmlutils.validation import ValidationOptions

model = Model("minimal_model", packages=[Package.FBC_V2])
cell = model.add(Compartment("cell", 1.0, port=True))
model.add(
    Species("S1", cell, initialConcentration=10.0, port=True),
    Species("S2", cell, initialConcentration=0.0),
    Parameter(
        "k1",
        0.1,
        name="rate constant for J0",
        sboTerm=SBO.QUANTITATIVE_SYSTEMS_DESCRIPTION_PARAMETER,
    ),
    Reaction("J0", "S1 -> S2", formula="k1 * S1"),
)

if __name__ == "__main__":
    from sbmlutils import log

    log.enable_rich_logging()

    create_model(
        model=model,
        filepath=Path.cwd() / f"{model.sid}.xml",
        validation_options=ValidationOptions(units_consistency=False),
    )
