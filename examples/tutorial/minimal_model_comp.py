"""Example creating composite model."""

from pathlib import Path

from sbmlutils.factory import *
from sbmlutils.factory.comp import flatten_sbml

n_cells = 5
# -------------------------------------------------------------------------------------
model = Model(
    "minimal_model_comp",
    notes="""
    Hierarchical model reusing the minimal model in composite model coupling.
    """,
    packages=[Package.COMP_V1],
)

# Each instance shares the parent compartment and species through its ports.
model.add(Parameter("D", 0.01))
for k in range(n_cells):
    cell = model.add(Compartment(f"cell{k}", 1.0))
    species = model.add(
        Species(f"S{k}", cell, initialConcentration=10.0 if k == 0 else 0.0)
    )
    source = model.add(
        ExternalModelDefinition(f"emd{k}", "minimal_model.xml", "minimal_model")
    )
    instance = model.add(Submodel(f"submodel{k}", source))
    for target, port in ((cell, "cell"), (species, "S1")):
        replacement_id = f"{target.sid}_RE"
        model.add(
            ReplacedElement(
                sid=replacement_id,
                metaId=replacement_id,
                elementRef=target,
                submodelRef=instance,
                portRef=f"{port}{PORT_SUFFIX}",
            )
        )

for k in range(n_cells - 1):
    model.add(Reaction(f"J{k}", f"S{k} <-> S{k + 1}", formula=f"D * (S{k} - S{k + 1})"))


def create(output_dir: Path) -> None:
    """Create model."""
    # create external model
    from examples.tutorial.minimal_model import model as minimal_model

    sbml_minimal_path = output_dir / f"{minimal_model.sid}.xml"
    create_model(
        model=minimal_model,
        filepath=sbml_minimal_path,
        validation_options=ValidationOptions(units_consistency=False),
    )

    # create comp model
    sbml_path = output_dir / f"{model.sid}.xml"
    sbml_path_flat = output_dir / f"{model.sid}_flat.xml"

    create_model(
        model=model,
        filepath=sbml_path,
        validation_options=ValidationOptions(units_consistency=False),
    )

    # flatten model
    flatten_sbml(sbml_path, sbml_flat_path=sbml_path_flat)


if __name__ == "__main__":
    from sbmlutils import log

    log.enable_rich_logging()

    create(output_dir=Path.cwd())
