"""Example creating random network."""

import random
from pathlib import Path

from sbmlutils.factory import *
from sbmlutils.validation import ValidationOptions

random.seed(1234)
n_species = 100
n_links = 10

# -------------------------------------------------------------------------------------
model = Model("random_network")
cell = model.add(Compartment("cell", 1.0))
for k in range(n_species):
    model.add(Species(f"S{k}", cell, initialConcentration=10.0))
model.add(Parameter("k", 0.1))

for k in range(n_links):
    k_source = random.randint(0, n_species - 1)
    k_target = random.randint(0, n_species - 1)

    model.add(
        Reaction(
            sid=f"J{k + 1}",
            equation=f"S{k_source} -> S{k_target}",
            formula=f"k * S{k_source}",
        ),
    )
# -------------------------------------------------------------------------------------

if __name__ == "__main__":
    from sbmlutils import log

    log.enable_rich_logging()

    create_model(
        model=model,
        filepath=Path.cwd() / f"{model.sid}.xml",
        validation_options=ValidationOptions(units_consistency=False),
    )
