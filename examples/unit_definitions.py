"""Example model with UnitDefinitions."""

from pathlib import Path

from examples import templates
from sbmlutils.factory import *


class U(Units):
    """UnitDefinitions."""

    mmole = unit()
    min = unit()
    kg = unit()
    per_kg = unit("1/kg")
    m2 = unit("meter^2")
    mM = unit("mmole/liter")
    mmole_per_min = unit("mmole/min")
    mmole_per_min_l = unit("mmole/min/l")
    l_per_min = unit("l/min")
    per_min = unit("1/min")
    s = unit("second")
    mg = unit()
    ml = unit()
    hr = unit()
    per_hr = unit("1/hr")
    cm = unit()
    mg_per_l = unit("mg/l")
    mg_per_g = unit("mg/g")
    mg_per_hr = unit("mg/hr")
    l_per_hr = unit("l/hr")
    l_per_kg = unit("l/kg")
    l_per_ml = unit("l/ml")
    g_per_mole = unit("g/mole")
    m2_per_kg = unit("meter^2/kg")
    mg_per_min = unit("mg/min")
    mmole_per_hr = unit("mmole/hr")
    mmole_per_min_kg = unit("mmole/min/kg")
    mmole_per_hr_ml = unit("mmole/hr/ml")
    ml_per_s = unit("ml/s")
    ml_per_s_kg = unit("ml/s/kg")
    ml_per_l = unit("ml/l")
    mul_per_g = unit("microliter/g")
    mul_per_min_mg = unit("microliter/min/mg")
    min_per_day = unit("min/day")
    min_per_hr = unit("min/hr")
    s_per_min = unit("s/min")
    s_per_hr = unit("s/hr")
    mg_per_day = unit("mg/day")


model = Model(
    "unit_definitions",
    name="model with UnitDefinitions",
    notes="""
    # Model with UnitDefinitions
    This example demonstrates how to create UnitDefinitions.
    """
    + templates.terms_of_use,
    creators=templates.creators,
    units=U,
    model_units=ModelUnits(
        time=U.second,
        volume=U.liter,
        substance=U.mole,
        extent=U.mole,
        length=U.meter,
        area=U.m2,
    ),
)


if __name__ == "__main__":
    from sbmlutils import log

    log.enable_rich_logging()

    create_model(model=model, filepath=Path.cwd() / f"{model.sid}.xml")
