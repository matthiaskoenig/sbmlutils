"""FBC mass and charge example."""

from pathlib import Path

from examples import templates
from sbmlutils.factory import *
from sbmlutils.metadata import BQB, SBO


class U(Units):
    """UnitsDefinitions."""

    m2 = unit("meter^2")
    m3 = unit("meter^3")
    mole_per_s = unit("mole/s")


model = Model(
    sid="fbc_mass_charge",
    name="fbc model with mass and charge balance",
    packages=[Package.FBC_V2],
    notes="""
    # Model demonstrating mass and charge balance
    ## Description
    Test model demonstrating inline annotations.
    """
    + templates.terms_of_use,
    creators=templates.creators,
    units=U,
    model_units=ModelUnits(
        time=U.second,
        extent=U.mole,
        substance=U.mole,
        length=U.meter,
        area=U.m2,
        volume=U.m3,
    ),
    objects=[
        Compartment(
            sid="cyto",
            value="1.0 m3",
            unit=U.m3,
            constant=False,
            name="cytosol",
            sboTerm=SBO.PHYSICAL_COMPARTMENT,
            annotations=[
                (BQB.IS, "go/GO:0005829"),  # cytosol
                (BQB.IS, "https://en.wikipedia.org/wiki/Cytosol"),  # cytosol
            ],
        ),
        Species(
            sid="glc",
            compartment="cyto",
            initialConcentration=3.0,
            substanceUnit=U.mole,
            boundaryCondition=True,
            name="D-glucose",
            sboTerm=SBO.SIMPLE_CHEMICAL,
            charge=0.5,
            chemicalFormula="C6H12O6",
            annotations=[(BQB.IS, "vmhmetabolite/glc_D")],
        ),
        Species(
            sid="atp",
            compartment="cyto",
            initialConcentration=3.0,
            substanceUnit=U.mole,
            boundaryCondition=True,
            name="ATP",
            sboTerm=SBO.SIMPLE_CHEMICAL,
            charge=-4,
            chemicalFormula="C10H12N5O13P3",
            annotations=[(BQB.IS, "vmhmetabolite/atp")],
        ),
        Species(
            sid="glc6p",
            compartment="cyto",
            initialConcentration=3.0,
            substanceUnit=U.mole,
            boundaryCondition=True,
            name="glucose-6 phosphate",
            sboTerm=SBO.SIMPLE_CHEMICAL,
            charge=-2,
            chemicalFormula="C6H11O9P",
            annotations=[(BQB.IS, "vmhmetabolite/g6p")],
        ),
        Species(
            sid="adp",
            compartment="cyto",
            initialConcentration=3.0,
            substanceUnit=U.mole,
            boundaryCondition=True,
            name="ADP",
            sboTerm=SBO.SIMPLE_CHEMICAL,
            charge=-3,
            chemicalFormula="C10H12N5O10P2",
            annotations=[(BQB.IS, "vmhmetabolite/adp")],
        ),
        Species(
            sid="h",
            compartment="cyto",
            initialConcentration=3.0,
            substanceUnit=U.mole,
            boundaryCondition=True,
            name="H+",
            sboTerm=SBO.SIMPLE_CHEMICAL,
            charge=1,
            chemicalFormula="H",
            annotations=[(BQB.IS, "vmhmetabolite/h")],
        ),
        Parameter(sid="HEX1_v", value=1.0, unit=U.mole_per_s),
        Reaction(
            sid="HEX1",
            name="Hexokinase (D-Glucose:ATP)",
            equation="glc + atp -> glc6p + adp + h",
            sboTerm=SBO.BIOCHEMICAL_REACTION,
            compartment="cyto",
            pars=[],
            formula=("HEX1_v", U.mole_per_s),
            annotations=[
                (
                    BQB.IS,
                    "vmhreaction/HEX1",
                )
            ],
        ),
    ],
)

# Add custom annotations to two existing elements.
model.species.glc.annotations.extend(
    [
        (BQB.IS, "bigg.metabolite/glc__D"),
        (BQB.IS, "kegg.compound/C00031"),
        (BQB.IS, "hmdb/HMDB0000122"),
        (BQB.IS, "chebi/CHEBI:0004167"),
    ]
)
model.reaction.HEX1.annotations.extend(
    [
        (BQB.IS, "ec-code/2.7.1.1"),
        (BQB.IS, "ec-code/2.7.1.2"),
        (BQB.IS, "kegg.reaction/R00299"),
        (BQB.IS, "rhea/17828"),
    ]
)


if __name__ == "__main__":
    from sbmlutils import log

    log.enable_rich_logging()

    create_model(model=model, filepath=Path.cwd() / f"{model.sid}.xml")
