"""Multiple model definitions."""

from pathlib import Path

from examples import templates
from sbmlutils.factory import *


class U(Units):
    """UnitsDefinitions."""

    min = unit()
    mmole = unit()
    m2 = unit("meter^2")


model = Model(
    "model_definitions",
    creators=templates.creators,
    notes="""
    # Example model with multiple ModelDefinitions.
    """
    + templates.terms_of_use,
    packages=[Package.COMP_V1],
    units=U,
    model_units=ModelUnits(
        time=U.min,
        extent=U.mmole,
        substance=U.mmole,
        length=U.meter,
        area=U.m2,
        volume=U.liter,
    ),
    objects=[
        Compartment("c", value=2.0, unit=U.liter),
        Species(
            "A1",
            initialAmount=1.0,
            constant=False,
            substanceUnit=U.mmole,
            compartment="c",
            hasOnlySubstanceUnits=True,
        ),
    ],
)


model.add(
    ModelDefinition(
        sid="m1",
        name="Model Definition 1",
        # units=model.units,
        objects=[
            Compartment("d", value=1.0, unit=U.liter),
            Species(
                "A",
                initialAmount=1.0,
                constant=False,
                # substanceUnit=U.mmole,
                compartment="d",
                hasOnlySubstanceUnits=True,
            ),
        ],
    )
)

if __name__ == "__main__":
    from sbmlutils import log

    log.enable_rich_logging()

    create_model(
        model=model,
        filepath=Path.cwd() / f"{model.sid}.xml",
        validation_options=ValidationOptions(units_consistency=False),
    )
