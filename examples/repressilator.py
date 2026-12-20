"""Repressilator from BioModels BIOMD0000000012, expressed in SBML Level 3.

The reactions and initial amounts follow the Antimony tutorial. Rates use
minutes throughout. The Hill function uses a dimensionless ratio so changing
the Hill coefficient does not affect the units.
"""

from sbmlutils.factory import (
    AssignmentRule,
    Compartment,
    Model,
    ModelUnits,
    Parameter,
    Reaction,
    Species,
    Units,
    unit,
)


class U(Units):
    """Time and production rates for molecular counts."""

    minute = unit()
    per_minute = unit("1/minute")
    item_per_minute = unit("item/minute")


def repressilator() -> Model:
    """Build a fresh three-gene oscillator with cyclic transcriptional repression."""
    model = Model(
        "repressilator",
        name="Repressilator",
        notes="""
        # Repressilator
        LacI represses TetR, TetR represses cI and cI represses LacI.
        The initial TetR mRNA breaks the symmetry of the three genes.

        [Elowitz and Leibler (2000)](https://identifiers.org/pubmed/10659856),
        [BioModels BIOMD0000000012](https://identifiers.org/biomodels.db/BIOMD0000000012).
        """,
        units=U,
        model_units=ModelUnits(
            time=U.minute, extent=U.item, substance=U.item, volume=U.litre
        ),
    )
    cell = model.add(Compartment("cell", 1.0, U.litre))
    model.add(
        Parameter("n", 2, U.dimensionless, name="Hill coefficient"),
        Parameter("KM", 40, U.item, name="Repressor count at half inhibition"),
        Parameter("eff", 20, U.dimensionless, name="Translation efficiency"),
        Parameter("tau_mRNA", 2, U.minute, name="mRNA half-life"),
        Parameter("tau_prot", 10, U.minute, name="Protein half-life"),
        # The Antimony tutorial gives these two rates in molecules per second.
        Parameter("ps_a", 0.5 * 60, U.item_per_minute, name="Active transcription"),
        Parameter("ps_0", 0.0005 * 60, U.item_per_minute, name="Basal transcription"),
        AssignmentRule("kd_mRNA", "ln(2 dimensionless) / tau_mRNA", U.per_minute),
        AssignmentRule("kd_prot", "ln(2 dimensionless) / tau_prot", U.per_minute),
        AssignmentRule("k_tl", "eff * kd_mRNA", U.per_minute),
    )
    for rna, gene, repressor in (
        ("X", "LacI", "PZ"),
        ("Y", "TetR", "PX"),
        ("Z", "cI", "PY"),
    ):
        protein = f"P{rna}"
        model.add(
            Species(
                rna,
                cell,
                initialAmount=20 if rna == "Y" else 0,
                hasOnlySubstanceUnits=True,
                name=f"{gene} mRNA",
            ),
            Species(
                protein,
                cell,
                initialAmount=0,
                hasOnlySubstanceUnits=True,
                name=f"{gene} protein",
            ),
            Reaction(
                f"transcribe_{rna}",
                f"-> {rna} [{repressor}]",
                formula=f"ps_0 + (ps_a - ps_0) / (1 dimensionless + ({repressor} / KM)^n)",
            ),
            Reaction(
                f"translate_{rna}", f"-> {protein} [{rna}]", formula=f"k_tl * {rna}"
            ),
            Reaction(f"degrade_{rna}", f"{rna} ->", formula=f"kd_mRNA * {rna}"),
            Reaction(
                f"degrade_{protein}", f"{protein} ->", formula=f"kd_prot * {protein}"
            ),
        )
    return model


if __name__ == "__main__":
    repressilator().plot(sbml_version=2)
