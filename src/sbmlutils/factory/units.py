"""The units of a model.

`Unit`, `UnitDefinition` and `Units`, which a model definition declares
its units with, `ModelUnits`, the units of the model itself, and
`ValueWithUnit`, the base of the elements which carry a unit.
"""

from __future__ import annotations

import contextlib
import inspect
import logging
import math
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any, ClassVar, Literal

import libsbml

from sbmlutils._native import current_core
from sbmlutils.factory._core import (
    KeyValuePair,
    OptionalAnnotationsType,
    Sbase,
    Value,
    _check_attribute,
)
from sbmlutils.notes import Notes
from sbmlutils.validation import check

if TYPE_CHECKING:
    from sbmlutils.factory._pint import Q_ as Q_
    from sbmlutils.factory._pint import ureg as ureg
    from sbmlutils.factory.distrib import Uncertainty

logger = logging.getLogger(__name__)


def __getattr__(name: str) -> object:
    """Expose the shared Pint registry and quantity class on demand."""
    if name in {"ureg", "Q_"}:
        from sbmlutils.factory import _pint

        return getattr(_pint, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    """Include the lazy Pint exports in introspection."""
    return sorted(set(globals()) | {"ureg", "Q_"})


type UnitType = UnitDefinition | str | None


class ModelUnits:
    """Class for storing model units information.

    The ModelUnits define globally the units for `time`, `extent`, `substance`,
    `length`, `area` and `volume`.

    The following SBML Level 3 base units can be used.

       ampere         farad  joule     lux     radian     volt
       avogadro       gram   katal     metre   second     watt
       becquerel      gray   kelvin    mole    siemens    weber
       candela        henry  kilogram  newton  sievert
       coulomb        hertz  litre     ohm     steradian
       dimensionless  item   lumen     pascal  tesla
    """

    def __init__(
        self,
        time: UnitType = None,
        extent: UnitType = None,
        substance: UnitType = None,
        length: UnitType = None,
        area: UnitType = None,
        volume: UnitType = None,
    ):
        """Construct ModelUnits."""
        self.time = time
        self.extent = extent
        self.substance = substance
        self.length = length
        self.area = area
        self.volume = volume

    @staticmethod
    def set_model_units(model: libsbml.Model, model_units: ModelUnits) -> None:
        """Set the main units in model from dictionary.

        Setting the model units is important for understanding the model
        dynamics.
        Allowed keys are:
            time
            extent
            substance
            length
            area
            volume

        :param model: SBMLModel
        :param model_units: dict of units
        :return:
        """
        if isinstance(model_units, dict):
            logger.error(
                "Providing model units as dict is deprecated, use 'ModelUnits' instead."
            )
            model_units = ModelUnits(**model_units)

        if not model_units:
            if Sbase._authoring_hints.get():
                logger.warning(
                    "Model units should be set for a model. These can be stored "
                    "using the 'model_units' on a model definition."
                )
        else:
            for key in ("time", "extent", "substance", "length", "area", "volume"):
                if getattr(model_units, key) is None:
                    if Sbase._authoring_hints.get():
                        # strongly recommended fields warn, optional ones are
                        # debug detail: logging is for problems, see
                        # `sbmlutils.console`
                        logger.log(
                            logging.WARNING
                            if key in ["time", "extent", "substance", "volume"]
                            else logging.DEBUG,
                            "'%s' should be set in 'model_units'.",
                            key,
                        )

                    continue

                unit: str | UnitDefinition = getattr(model_units, key)
                uid = UnitDefinition.get_uid_for_unit(unit=unit)
                # set the values; the six unit attributes of a model are SBML
                # L3 only, and below L3 every one of them answers
                # `LIBSBML_UNEXPECTED_ATTRIBUTE`. The report names the
                # attribute as the document spells it, not as the field of
                # `ModelUnits` is called
                setter, attribute = {
                    "time": (model.setTimeUnits, "timeUnits"),
                    "extent": (model.setExtentUnits, "extentUnits"),
                    "substance": (model.setSubstanceUnits, "substanceUnits"),
                    "length": (model.setLengthUnits, "lengthUnits"),
                    "area": (model.setAreaUnits, "areaUnits"),
                    "volume": (model.setVolumeUnits, "volumeUnits"),
                }[key]
                _check_attribute(
                    setter(uid), model, attribute, uid, f"Model({model.getId()})"
                )


class Unit:
    """A single unit of a `UnitDefinition`.

    Corresponds to the information in a `libsbml.Unit`, i.e. one factor of a
    unit definition. An SBML unit is `(multiplier * 10^scale * kind)^exponent`.
    """

    def __init__(
        self,
        kind: str,
        exponent: float = 1.0,
        scale: int = 0,
        multiplier: float = 1.0,
    ):
        """Construct a Unit.

        Args:
            kind: the SBML unit kind, e.g. `"litre"`
            exponent: the exponent of the unit
            scale: the decimal scale of the unit
            multiplier: the multiplier of the unit
        """
        self.kind = kind
        self.exponent = exponent
        self.scale = scale
        self.multiplier = multiplier

    def __repr__(self) -> str:
        """Get string representation."""
        return (
            f"Unit({self.kind}, exponent={self.exponent}, "
            f"scale={self.scale}, multiplier={self.multiplier})"
        )

    def __eq__(self, other: object) -> bool:
        """Compare two units."""
        if not isinstance(other, Unit):
            return NotImplemented
        return (
            self.kind == other.kind
            and self.exponent == other.exponent
            and self.scale == other.scale
            and self.multiplier == other.multiplier
        )

    def __hash__(self) -> int:
        """Get hash of the unit."""
        return hash((self.kind, self.exponent, self.scale, self.multiplier))

    def create_sbml(self, udef: libsbml.UnitDefinition) -> libsbml.Unit:
        """Create the libsbml.Unit in the given libsbml.UnitDefinition.

        Args:
            udef: the libsbml.UnitDefinition the unit is created in

        Returns:
            the created libsbml.Unit
        """
        unit: libsbml.Unit = udef.createUnit()
        kind: int = libsbml.UnitKind_forName(self.kind)
        if kind == libsbml.UNIT_KIND_INVALID:
            logger.error("'%s' is not a valid SBML unit kind.", self.kind)
        check(unit.setKind(kind), f"Set kind '{self.kind}' on unit")
        check(unit.setExponent(float(self.exponent)), "Set exponent on unit")
        check(unit.setScale(int(self.scale)), "Set scale on unit")
        check(unit.setMultiplier(float(self.multiplier)), "Set multiplier on unit")
        return unit


class UnitDefinition(Sbase):
    """Unit.

    Corresponds to the information in the libsbml.UnitDefinition.
    """

    _hint_sbo_term: ClassVar[bool] = False

    #: the unit definitions of a model live in a namespace of their own, which
    #: comp names by `comp:unitRef`, see `Sbase._port_reference`
    _port_reference: ClassVar[Literal["idRef", "unitRef", "metaIdRef"]] = "unitRef"

    _pint2sbml: ClassVar[dict[str, int]] = {
        "dimensionless": libsbml.UNIT_KIND_DIMENSIONLESS,
        "ampere": libsbml.UNIT_KIND_AMPERE,
        # None: libsbml.UNIT_KIND_BECQUEREL,
        # "becquerel": libsbml.UNIT_KIND_BECQUEREL,
        "candela": libsbml.UNIT_KIND_CANDELA,
        "degree_Celsius": libsbml.UNIT_KIND_CELSIUS,
        "coulomb": libsbml.UNIT_KIND_COULOMB,
        "farad": libsbml.UNIT_KIND_FARAD,
        "gram": libsbml.UNIT_KIND_GRAM,
        "gray": libsbml.UNIT_KIND_GRAY,
        "henry": libsbml.UNIT_KIND_HENRY,
        "hertz": libsbml.UNIT_KIND_HERTZ,
        "item": libsbml.UNIT_KIND_ITEM,
        "joule": libsbml.UNIT_KIND_JOULE,
        "kelvin": libsbml.UNIT_KIND_KELVIN,
        "kilogram": libsbml.UNIT_KIND_KILOGRAM,
        "liter": libsbml.UNIT_KIND_LITRE,
        "meter": libsbml.UNIT_KIND_METRE,
        "mole": libsbml.UNIT_KIND_MOLE,
        "newton": libsbml.UNIT_KIND_NEWTON,
        "ohm": libsbml.UNIT_KIND_OHM,
        "pascal": libsbml.UNIT_KIND_PASCAL,
        "second": libsbml.UNIT_KIND_SECOND,
        "siemens": libsbml.UNIT_KIND_SIEMENS,
        "sievert": libsbml.UNIT_KIND_SIEVERT,
        "volt": libsbml.UNIT_KIND_VOLT,
        "watt": libsbml.UNIT_KIND_WATT,
    }
    # see https://github.com/hgrecco/pint/blob/master/pint/default_en.txt
    _prefixes: ClassVar[dict[str, float]] = {
        "yocto": 1e-24,
        "zepto": 1e-21,
        "atto": 1e-18,
        "femto": 1e-15,
        "pico": 1e-12,
        "nano": 1e-9,
        "micro": 1e-6,
        "milli": 1e-3,
        "centi": 1e-2,
        "deci": 1e-1,
        "deca": 1e1,
        "hecto": 1e2,
        "kilo": 1e3,
        "mega": 1e6,
        "giga": 1e9,
        "tera": 1e12,
        "peta": 1e15,
        "exa": 1e18,
        "zetta": 1e21,
        "yotta": 1e24,
    }

    def __init__(
        self,
        sid: str,
        definition: str | int | None = None,
        units: list[Unit] | None = None,
        name: str | None = None,
        sboTerm: str | None = None,
        metaId: str | None = None,
        annotations: OptionalAnnotationsType = None,
        notes: str | Notes | None = None,
        keyValuePairs: list[KeyValuePair] | None = None,
        port: Any = None,
        replacedBy: Any | None = None,
    ):
        """Construct UnitDefinition.

        A unit definition is either written as a pint expression in
        `definition`, which is the authoring style, or as the explicit list of
        `units` it consists of, which is what the parser reads from a file.

        Args:
            sid: the id of the unit definition
            definition: the pint expression, e.g. `"mmole/liter"`, or a
                libsbml unit kind (`libsbml.UNIT_KIND_*`) for a base unit,
                which writes no unit definition; defaults to `sid`
            units: the explicit units of the definition; they take precedence
                over `definition`
            name: the name of the unit definition
            sboTerm: the SBO term of the unit definition
            metaId: the meta id of the unit definition
            annotations: the annotations of the unit definition
            notes: the notes of the unit definition
            keyValuePairs: the key value pairs of the unit definition
            port: the port of the unit definition
            replacedBy: the comp ReplacedBy of the unit definition
        """
        super().__init__(
            sid=sid,
            name=name,
            sboTerm=sboTerm,
            metaId=metaId,
            annotations=annotations,
            notes=notes,
            keyValuePairs=keyValuePairs,
            port=port,
            replacedBy=replacedBy,
        )

        self.units = units
        self.definition: str | int = definition if definition is not None else sid
        if not self.name and units is None and isinstance(self.definition, str):
            # the pint expression is the readable label of the definition; with
            # explicit units the definition is only the id and would make a
            # meaningless name, and a unit kind is a number
            self.name = self.definition

    def __repr__(self) -> str:
        """Get the string representation of the unit definition.

        The representation is deterministic, the API reference renders the
        default unit of the elements with it. A libsbml unit kind is shown by
        the name of its constant.
        """
        if self.units is not None:
            return f"UnitDefinition({self.sid!r}, units={self.units!r})"
        if isinstance(self.definition, int):
            constant = f"UNIT_KIND_{libsbml.UnitKind_toString(self.definition).upper()}"
            if getattr(libsbml, constant, None) == self.definition:
                return f"UnitDefinition({self.sid!r}, libsbml.{constant})"
        return f"UnitDefinition({self.sid!r}, {self.definition!r})"

    def create_sbml(self, model: libsbml.Model) -> libsbml.UnitDefinition | None:
        """Create libsbml.UnitDefinition.

        Args:
            model: the libsbml.Model the unit definition is created in

        Returns:
            the created libsbml.UnitDefinition, `None` for a base unit kind
        """
        if self.units is None and isinstance(self.definition, int):
            # libsbml unit kind, the unit definition is a base unit
            return None

        obj: libsbml.UnitDefinition = model.createUnitDefinition()

        units = self.units if self.units is not None else self._units_from_definition()
        for unit in units:
            unit.create_sbml(obj)

        self._set_fields(obj, model)
        self.create_port(model)
        return obj

    def _units_from_definition(self) -> list[Unit]:
        """Compile a supported expression in Rust or use the full Pint registry.

        Returns:
            the units the pint expression of `definition` resolves to

        Raises:
            UndefinedUnitError: if the expression is not valid pint syntax
            ValueError: if a unit of the expression has no SBML unit kind, or
                the magnitude has no finite, non-zero root under the exponent
                of the first unit
        """
        core = current_core()
        if (
            core is not None
            and hasattr(core, "parse_unit")
            and isinstance(self.definition, str)
        ):
            try:
                factors = core.parse_unit(self.definition)
            except ValueError:
                # The full Pint registry also handles custom names and conversions.
                pass
            else:
                return [Unit(**factor) for factor in factors]

        from pint import UndefinedUnitError

        from sbmlutils.factory._pint import Q_, ureg

        try:
            quantity = Q_(self.definition)
        except UndefinedUnitError as err:
            logger.error(
                "Unit definition '%s' is not valid pint syntax, %s.",
                self.definition,
                err,
            )
            raise

        magnitude, units_tuple = quantity.to_tuple()
        # pint types the units as a fixed length tuple, it is empty for a number
        units: list[Sequence[Any]] = list(units_tuple)

        sbml_units: list[Unit] = []
        if units:
            for k, item in enumerate(units):
                prefix, unit_name, _suffix = ureg.parse_unit_name(item[0])[0]
                exponent = float(item[1])
                # An SBML unit is (multiplier * 10^scale * kind)^exponent, so
                # the factors of the unit itself (prefix, conversion to the
                # kind) go into the multiplier as they are, and the magnitude
                # of the expression, which the first unit carries, is rooted
                # by the signed exponent to come out of the power unchanged.
                multiplier = 1.0
                if k == 0:
                    try:
                        multiplier = math.pow(magnitude, 1.0 / exponent)
                    except (ValueError, OverflowError, ZeroDivisionError):
                        multiplier = math.nan
                    if not math.isfinite(multiplier) or multiplier == 0.0:
                        msg = (
                            f"The magnitude '{magnitude}' of unit definition "
                            f"'{self.definition}' cannot be carried by the "
                            f"unit '{item[0]}' with exponent '{exponent}'."
                        )
                        logger.error(msg)
                        raise ValueError(msg)

                if prefix:
                    multiplier = multiplier * self.__class__._prefixes[prefix]

                # the pint path cannot resolve a scale, it is part of the
                # multiplier; only a parsed unit definition carries a scale
                scale = 0
                # resolve the kind (this is already a unit known by libsbml)
                kind = self.__class__._pint2sbml.get(unit_name, None)
                if kind is None:
                    # we have to bring the unit to base units, the conversion
                    # factor belongs to one unit and is not rooted either
                    uq = Q_(unit_name).to_base_units()
                    multiplier = multiplier * uq.magnitude
                    kind = self.__class__._pint2sbml.get(str(uq.units), None)
                    if kind is None:
                        msg = (
                            f"Unit '{uq.units}' in definition "
                            f"'{self.definition}' could not be converted to SBML."
                        )
                        logger.error(msg)
                        raise ValueError(msg)

                sbml_units.append(
                    Unit(
                        kind=libsbml.UnitKind_toString(kind),
                        exponent=exponent,
                        scale=scale,
                        multiplier=float(multiplier),
                    )
                )
        else:
            # only magnitude (units canceled)
            kind = self.__class__._pint2sbml["dimensionless"]
            sbml_units.append(
                Unit(
                    kind=libsbml.UnitKind_toString(kind),
                    exponent=1.0,
                    scale=0,
                    multiplier=float(magnitude),
                )
            )

        return sbml_units

    @staticmethod
    def get_uid_for_unit(unit: UnitDefinition | str | None) -> str | None:
        """Get unit id for the given unit.

        Args:
            unit: a UnitDefinition or the id of one

        Returns:
            the unit id, `None` if no unit was given

        Raises:
            ValueError: if the unit is neither a `UnitDefinition` nor a unit
                id; the value would otherwise reach a libsbml setter and
                surface as a SWIG `TypeError` which names neither the value
                nor the element it was set on
        """
        if unit is None:
            return None
        if isinstance(unit, UnitDefinition):
            return unit.sid
        if not isinstance(unit, str):
            raise ValueError(
                f"A unit must be a UnitDefinition or the id of one, but "
                f"'{unit}' is '{type(unit)}'."
            )
        return unit


class Units:
    """Base class for unit definitions."""

    # libsbml units
    dimensionless = UnitDefinition(
        "dimensionless", libsbml.UNIT_KIND_DIMENSIONLESS, name="dimensionless"
    )
    ampere = UnitDefinition("ampere", libsbml.UNIT_KIND_AMPERE, name="ampere")
    becquerel = UnitDefinition(
        "becquerel", libsbml.UNIT_KIND_BECQUEREL, name="becquerel"
    )
    candela = UnitDefinition("candela", libsbml.UNIT_KIND_CANDELA, name="candela")
    degree_Celsius = UnitDefinition(
        "degree_Celsius", libsbml.UNIT_KIND_CELSIUS, name="degree_Celsius"
    )
    coulomb = UnitDefinition("coulomb", libsbml.UNIT_KIND_COULOMB, name="coulomb")
    farad = UnitDefinition("farad", libsbml.UNIT_KIND_FARAD, name="farad")
    gram = UnitDefinition("gram", libsbml.UNIT_KIND_GRAM, name="gram")
    gray = UnitDefinition("gray", libsbml.UNIT_KIND_GRAY, name="gray")
    hertz = UnitDefinition("hertz", libsbml.UNIT_KIND_HERTZ, name="hertz")
    item = UnitDefinition("item", libsbml.UNIT_KIND_ITEM, name="item")
    kelvin = UnitDefinition("kelvin", libsbml.UNIT_KIND_KELVIN, name="kelvin")
    kilogram = UnitDefinition("kilogram", libsbml.UNIT_KIND_KILOGRAM, name="kilogram")
    liter = UnitDefinition("litre", libsbml.UNIT_KIND_LITRE, name="liter")
    litre = UnitDefinition("litre", libsbml.UNIT_KIND_LITRE, name="liter")
    meter = UnitDefinition("metre", libsbml.UNIT_KIND_METRE, name="meter")
    metre = UnitDefinition("metre", libsbml.UNIT_KIND_METRE, name="metre")
    mole = UnitDefinition("mole", libsbml.UNIT_KIND_MOLE, name="mole")
    newton = UnitDefinition("newton", libsbml.UNIT_KIND_NEWTON, name="newton")
    ohm = UnitDefinition("ohm", libsbml.UNIT_KIND_OHM, name="ohm")
    second = UnitDefinition("second", libsbml.UNIT_KIND_SECOND, name="second")
    volt = UnitDefinition("volt", libsbml.UNIT_KIND_VOLT, name="volt")

    @classmethod
    def attributes(cls) -> list[tuple[str, str | UnitDefinition]]:
        """Get the attributes list."""
        attributes = inspect.getmembers(cls, lambda a: not (inspect.isroutine(a)))
        return [
            a for a in attributes if not (a[0].startswith("__") and a[0].endswith("__"))
        ]


def _check_unit_type(unit: Any, attribute: str, owner: object) -> None:
    """Warn if a unit attribute is neither a `UnitDefinition` nor a unit id.

    The value is passed on either way, `UnitDefinition.get_uid_for_unit`
    refuses it when the element is written. The warning is the early hint
    which names the attribute and the element it was given on.

    Args:
        unit: the value given for the unit attribute
        attribute: the name of the attribute, e.g. `substanceUnit`
        owner: the element the attribute belongs to, which the warning names
    """
    if unit is not None and not isinstance(unit, (UnitDefinition, str)):
        logger.warning(
            "'%s' must be a UnitDefinition or a unit id, but '%s' in '%s' is '%s'.",
            attribute,
            unit,
            owner,
            type(unit),
        )


class ValueWithUnit(Value):
    """Helper class.

    The value field is a helper storage field which is used differently by different
    subclasses.
    """

    def __repr__(self) -> str:
        """Get string representation."""
        return f"{self.sid} = {self.value} [{self.unit}]"

    def __init__(
        self,
        sid: str | None,
        value: str | float | None,
        unit: UnitType = Units.dimensionless,
        name: str | None = None,
        sboTerm: str | None = None,
        metaId: str | None = None,
        annotations: OptionalAnnotationsType = None,
        notes: str | Notes | None = None,
        keyValuePairs: list[KeyValuePair] | None = None,
        port: Any = None,
        uncertainties: list[Uncertainty] | None = None,
        replacedBy: Any | None = None,
    ):
        """Construct the value with its unit.

        Args:
            sid: the id of the element
            value: the value, a number or a formula
            unit: the unit of the value, a `UnitDefinition` or a unit id
            name: the name of the element
            sboTerm: the SBO term of the element
            metaId: the metaid of the element
            annotations: the annotations of the element
            notes: the notes of the element
            keyValuePairs: the fbc key-value pairs of the element
            port: the comp port of the element, see `Sbase.create_port`
            uncertainties: the distrib uncertainties of the element
            replacedBy: the comp replacement of the element
        """
        super().__init__(
            sid,
            value,
            name=name,
            sboTerm=sboTerm,
            metaId=metaId,
            port=port,
            annotations=annotations,
            notes=notes,
            keyValuePairs=keyValuePairs,
            uncertainties=uncertainties,
            replacedBy=replacedBy,
        )
        self.unit = unit
        _check_unit_type(self.unit, "unit", self)

    def _set_fields(self, sbase: Any, model: libsbml.Model) -> None:
        super()._set_fields(sbase, model)
        if self.unit is not None:
            if sbase.getTypeCode() in [
                libsbml.SBML_ASSIGNMENT_RULE,
                libsbml.SBML_RATE_RULE,
                libsbml.SBML_ALGEBRAIC_RULE,
            ]:
                # AssignmentRules, RateRules and AlgebraicRules have no units
                pass
            else:
                uid = UnitDefinition.get_uid_for_unit(unit=self.unit)
                check(sbase.setUnits(uid), f"Set unit '{uid}' on {sbase}")


_SHORT_NAMES = {
    "metre": "m",
    "meter": "m",
    "liter": "l",
    "litre": "l",
    "dimensionless": "-",
    "second": "s",
}


#: units which are named for a multiple of an SBML base unit, as
#: (kind, factor, name); a factor is compared to the unit, never the text
_NAMED_UNITS: list[tuple[str, float, str]] = [
    ("second", 60.0, "min"),
    ("second", 3600.0, "hr"),
    ("second", 86400.0, "day"),
    ("metre", 0.01, "cm"),
]


def _unit_term_to_string(factor: float, kind: str) -> str:
    """Render a unit term `factor * kind` without its exponent.

    A factor which names a unit of its own (60 second is `min`) is rendered by
    that name. Otherwise the term is brought to the closest SI prefix and a
    magnitude which is not 1 is kept as a number in front of the unit,
    `160 s` or `2.1 g`. A dimensionless term is rendered by its magnitude
    only, and by the empty string if that is 1.

    Args:
        factor: the multiplier times ten to the power of the scale of the unit
        kind: the SBML unit kind, as `libsbml.UnitKind_toString` names it

    Returns:
        the short string of the term
    """
    for named_kind, named_factor, name in _NAMED_UNITS:
        if kind == named_kind and math.isclose(
            factor, named_factor, rel_tol=1e-5, abs_tol=1e-8
        ):
            return name

    from sbmlutils.factory._pint import Q_

    term = Q_(factor, kind)
    with contextlib.suppress(KeyError):
        term = term.to_compact()

    unit = f"{term.units:~}"
    magnitude = float(term.magnitude)
    if math.isclose(magnitude, 1.0, rel_tol=1e-5):
        return unit
    number = f"{magnitude:g}"
    return f"{number} {unit}" if unit else number


def _group(term: str, left: str, right: str) -> str:
    """Enclose a term which consists of a magnitude and a unit in brackets.

    Args:
        term: the rendered unit term, e.g. `160 s` or `(2.1 g)^2`
        left: the opening bracket
        right: the closing bracket

    Returns:
        the term, enclosed if it has a magnitude which is not yet enclosed
    """
    if " " in term and not term.startswith("("):
        return f"{left}{term}{right}"
    return term


def udef_to_string(
    udef: libsbml.UnitDefinition | str | None,
    model: libsbml.Model | None = None,
    format: str = "latex",
) -> str | None:
    """Render formatted string for units.

    Format can be either 'str' or 'latex'

    Units have the general format
        (multiplier * 10^scale *ukind)^exponent
        (m * 10^s *k)^e

    Returns None if udef is None or no units in UnitDefinition.

    :param udef: unit definition which is to be converted to string
    """
    if udef is None:
        return None

    ud: libsbml.UnitDefinition
    if isinstance(udef, str):
        # check for internal unit
        if libsbml.UnitKind_forName(udef) != libsbml.UNIT_KIND_INVALID:
            return _SHORT_NAMES.get(udef, udef)
        if model is None:
            raise ValueError(
                f"A model is required to resolve the unit definition '{udef}'."
            )
        ud = model.getUnitDefinition(udef)
    else:
        ud = udef

    # collect the terms of the nominator and the denominator
    noms: list[str] = []
    denoms: list[str] = []
    if ud:
        for u in ud.getListOfUnits():
            m = u.getMultiplier()
            s: int = u.getScale()
            # a Level 3 exponent is a double, e.g. s^0.5
            e = u.getExponentAsDouble()
            k = libsbml.UnitKind_toString(u.getKind())

            # (m * 10^s * k)^e
            us = _unit_term_to_string(factor=float(m) * 10**s, kind=k)
            if not us or e == 0.0:
                continue
            if abs(e) != 1.0:
                exponent = f"{abs(e):g}"
                # the exponent applies to the magnitude as well: (2.1 g)^2
                us = f"({us})^{exponent}" if " " in us else f"{us}^{exponent}"

            (noms if e > 0.0 else denoms).append(us)

    if not ud:
        ustr = "-"
    elif format == "str":
        # a term with a magnitude is one term, mmol/(160 s) or 1/(160 s)
        if len(noms) > 1 or denoms:
            noms = [_group(t, "(", ")") for t in noms]
            denoms = [_group(t, "(", ")") for t in denoms]
        nom = "*".join(noms)
        denom = "/".join(denoms)
        if nom and denom:
            ustr = f"{nom}/{denom}"
        elif nom:
            ustr = nom
        elif denom:
            ustr = f"1/{denom}"
        else:
            ustr = "-"

    elif format == "latex":
        # the fraction groups nominator and denominator, a product does not
        if len(noms) > 1:
            noms = [_group(t, "\\left(", "\\right)") for t in noms]
        if len(denoms) > 1:
            denoms = [_group(t, "\\left(", "\\right)") for t in denoms]
        nom = " \\cdot ".join(noms)
        denom = " \\cdot ".join(denoms)
        if nom and denom:
            ustr = f"\\frac{{{nom}}}{{{denom}}}"
        elif nom:
            ustr = nom
        elif denom:
            ustr = f"\\frac{{1}}{{{denom}}}"
        else:
            ustr = "-"
    else:
        raise ValueError

    if ustr == "1":
        ustr = "-"

    return ustr
