"""Factory unit definitions work with and without python-libsbml."""

import subprocess
import sys

import pytest


def test_catalogue_matches_reference() -> None:
    """Preserve the historical integer values and strict writer checks."""
    libsbml = pytest.importorskip("libsbml")
    from sbmlutils.factory.units import _KIND_NAMES, _is_l3_kind

    assert len(_KIND_NAMES) == libsbml.UNIT_KIND_INVALID
    for i, name in enumerate(_KIND_NAMES):
        assert name == libsbml.UnitKind_toString(i)
        assert getattr(libsbml, f"UNIT_KIND_{name.upper()}") == i
        for version in (1, 2):
            assert _is_l3_kind(name, version) == libsbml.UnitKind_isValidUnitKindString(
                name, 3, version
            )
            assert not _is_l3_kind(name.upper(), version)


def test_native_units_without_libsbml() -> None:
    """Build and serialize base kinds, expressions and explicit factors without SWIG."""
    subprocess.run(
        [
            sys.executable,
            "-c",
            """
import sys
sys.modules["libsbml"] = None
from xml.etree import ElementTree as ET
from sbmlutils.factory import Model, ModelUnits, Parameter, Unit, Units, unit
from sbmlutils.factory.units import udef_to_string
from sbmlutils.native import use_python, use_rust

class U(Units):
    minute = unit("min")
    per_min = unit(units=[Unit("second", exponent=-1, multiplier=60)])

assert U.liter.sid == "litre"
assert U.meter.sid == "metre"
assert udef_to_string("second") == "s"
assert repr(U.mole) == "UnitDefinition('mole', libsbml.UNIT_KIND_MOLE)"
model = Model(
    "clock", units=U,
    model_units=ModelUnits(time=U.minute, substance=U.mole, volume=U.litre),
)
model.add(Parameter("k", 0.1, U.per_min))
with use_python():
    assert U.minute._units_from_definition() == [Unit("second", multiplier=60)]
with use_rust(allow_fallback=False) as session:
    assert U.minute._units_from_definition() == [Unit("second", multiplier=60)]
    doc = ET.fromstring(model.get_sbml())
    assert session.writes == 1
m = doc.find("{*}model")
assert m.get("timeUnits") == "minute"
assert m.get("volumeUnits") == "litre"
assert m.get("substanceUnits") == "mole"
assert m.find(".//{*}parameter").get("units") == "per_min"
defs = {d.get("id"): d.find(".//{*}unit") for d in m.findall(".//{*}unitDefinition")}
assert set(defs) == {"minute", "per_min"}
for sid, exponent in (("minute", 1), ("per_min", -1)):
    assert defs[sid].get("kind") == "second"
    assert float(defs[sid].get("multiplier")) == 60
    assert float(defs[sid].get("exponent")) == exponent
""",
        ],
        check=True,
    )
