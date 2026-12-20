"""AlgebraicRule example."""

from pathlib import Path

from examples import templates
from sbmlutils.factory import *


class U(Units):
    """UnitsDefinition."""

    hr = unit()
    mg = unit()
    m2 = unit("meter^2")
    kg = unit()
    l_per_hr = unit("liter/hr")
    l_per_kg = unit("liter/kg")
    mg_per_l = unit("mg/liter")
    mg_per_hr = unit("mg/hr")


model = Model(
    "algebraic_rule",
    name="model with AlgebraicRule",
    creators=templates.creators,
    notes="""
    # Example model demonstrating `AlgebraicRule`.
    """
    + templates.terms_of_use,
    units=U,
    model_units=ModelUnits(
        time=U.hr,
        extent=U.mg,
        substance=U.mg,
        length=U.meter,
        area=U.m2,
        volume=U.liter,
    ),
)

model.add(
    Parameter("Atot", 20, U.mg, constant=True, name="total A"),
    Parameter("A1", 15, U.mg, constant=False, name="A1"),
    Parameter("A2", 5, U.mg, constant=False, name="A2"),
)

model.add(
    AlgebraicRule("Atotal_rule", "Atot - (A1 + A2)", unit=U.mg),
)


if __name__ == "__main__":
    from sbmlutils import log

    log.enable_rich_logging()

    create_model(
        model=model,
        sbml_version=2,
        filepath=Path.cwd() / f"{model.sid}.xml",
    )
