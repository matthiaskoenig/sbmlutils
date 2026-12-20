"""Example creating minimal model.

This demonstrates just the very core SBML functionality.
"""

from pathlib import Path

from pymetadata.omex import EntryFormat, ManifestEntry, Omex

from examples.templates import creators, terms_of_use
from sbmlutils.console import console
from sbmlutils.factory import *
from sbmlutils.factory.comp import flatten_sbml

# -------------------------------------------------------------------------------------
model = Model(
    sid="omex_minimal",
    notes=terms_of_use,
    creators=creators,
)
cell = model.add(Compartment("cell", 1.0, port=True))
model.add(
    Species("S1", cell, initialConcentration=10.0, port=True),
    Species("S2", cell, initialConcentration=0.0),
    Parameter("k1", 0.1),
    Reaction("J0", "S1 -> S2", formula="k1 * S2"),
)

_m = Model(
    sid="omex_comp",
    notes="""
    Hierarchical model reusing the minimal model in composite model coupling.
    """,
)
_m.add(Parameter("D", 0.01))
n_cells = 5
for k in range(n_cells):
    compartment = _m.add(Compartment(f"cell{k}", 1.0))
    species = _m.add(
        Species(f"S{k}", compartment, initialConcentration=10.0 if k == 0 else 0.0)
    )
    source = _m.add(ExternalModelDefinition(f"emd{k}", f"{model.sid}.xml", model))
    instance = _m.add(Submodel(f"submodel{k}", source))
    for target, port in ((compartment, "cell"), (species, "S1")):
        replacement_id = f"{target.sid}_RE"
        _m.add(
            ReplacedElement(
                sid=replacement_id,
                metaId=replacement_id,
                elementRef=target,
                submodelRef=instance,
                portRef=f"{port}{PORT_SUFFIX}",
            )
        )

for k in range(n_cells - 1):
    _m.add(Reaction(f"J{k}", f"S{k} <-> S{k + 1}", formula=f"D * (S{k} - S{k + 1})"))

model_comp = _m


def create_omex(tmp_dir: Path | None = None) -> None:
    """Create omex with models."""
    output_dir = tmp_dir if tmp_dir else Path.cwd()
    sbml_path = output_dir / f"{model.sid}.xml"
    sbml_comp_path = output_dir / f"{_m.sid}.xml"
    sbml_comp_flat_path = output_dir / f"{_m.sid}_flat.xml"

    create_model(
        model=model,
        filepath=sbml_path,
        validation_options=ValidationOptions(units_consistency=False),
        sbml_level=3,
        sbml_version=1,
    )
    create_model(
        model=model_comp,
        filepath=sbml_comp_path,
        validation_options=ValidationOptions(units_consistency=False),
        sbml_level=3,
        sbml_version=1,
    )
    flatten_sbml(sbml_path=sbml_comp_path, sbml_flat_path=sbml_comp_flat_path)

    # Create COMBINE archive
    omex = Omex()
    for path in [sbml_path, sbml_comp_path, sbml_comp_flat_path]:
        omex.add_entry(
            entry_path=path,
            entry=ManifestEntry(
                format=EntryFormat.SBML_L3V1, location=f"./models/{path.name}"
            ),
        )
    omex_path = output_dir / f"{model_comp.sid}.omex"
    omex.to_omex(omex_path)
    console.print(f"OMEX created: {omex_path}")
    console.print(omex.manifest.model_dump())


if __name__ == "__main__":
    from sbmlutils import log

    log.enable_rich_logging()

    create_omex()
