"""Check the factory's Pint import boundary in a fresh interpreter."""

import subprocess
import sys


def test_native_unit_roundtrip_loads_pint_only_on_demand() -> None:
    """Explicit units survive parsing and writing without a Pint registry."""
    code = '''
import sys
import sbmlutils.factory as factory
from sbmlutils.parser import sbml_to_model

assert {"ureg", "Q_"} <= set(dir(factory))
assert "pint" not in sys.modules
model = sbml_to_model("""<sbml xmlns="http://www.sbml.org/sbml/level3/version1/core"
    level="3" version="1"><model id="m"><listOfUnitDefinitions>
    <unitDefinition id="mmol"><listOfUnits>
    <unit kind="mole" exponent="1" scale="-3" multiplier="1"/>
    </listOfUnits></unitDefinition></listOfUnitDefinitions></model></sbml>""")
doc = factory.Document(model).create_sbml()
native = doc.getModel().getUnitDefinition("mmol")
assert native.getUnit(0).getScale() == -3
assert "pint" not in sys.modules

from sbmlutils.native import use_python
from sbmlutils._native import current_core
if current_core() is not None:
    factory.UnitDefinition("ms_native", "millisecond").create_sbml(doc.getModel())
    assert "pint" not in sys.modules
if hasattr(current_core(), "format_unit"):
    assert factory.udef_to_string(native, format="str") == "mmol"
    for sid, expression, expected in [
        ("width", "inch", "25.4 mm"),
        ("concentration", "mM", "mmol/l"),
        ("field", "mT", "mT"),
    ]:
        unit = factory.UnitDefinition(sid, expression).create_sbml(doc.getModel())
        assert factory.udef_to_string(unit, format="str") == expected
    assert "pint" not in sys.modules
with use_python():
    factory.UnitDefinition("ms", "millisecond").create_sbml(doc.getModel())
assert "pint" in sys.modules
from sbmlutils.factory import Q_, ureg
from sbmlutils.factory import units
assert ureg is units.ureg
assert Q_ is units.Q_ is ureg.Quantity
assert Q_("1 item").dimensionless
assert Q_("2 item").to_base_units() == Q_(2)
ureg.define("customstride = 1.25 * meter")
custom = factory.UnitDefinition("stride", "customstride").create_sbml(doc.getModel())
assert custom.getUnit(0).getMultiplier() == 1.25
'''
    subprocess.run([sys.executable, "-c", code], check=True)
