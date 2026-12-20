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
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, ClassVar, Literal, TypedDict, Unpack, cast

from sbmlutils._libsbml import libsbml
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
    def _report_missing_unit(key: str) -> None:
        """Warn for strongly recommended units and log optional ones at debug."""
        logger.log(
            logging.WARNING
            if key in ("time", "extent", "substance", "volume")
            else logging.DEBUG,
            "'%s' should be set in 'model_units'.",
            key,
        )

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
                        ModelUnits._report_missing_unit(key)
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
        *,
        metadata: Sbase | None = None,
    ):
        """Construct a Unit.

        Args:
            kind: the SBML unit kind, e.g. `"litre"`
            exponent: the exponent of the unit
            scale: the decimal scale of the unit
            multiplier: the multiplier of the unit
            metadata: optional SBML fields on the factor itself. Equality and
                hashing compare the numerical definition of the unit.
        """
        self.kind = kind
        self.exponent = exponent
        self.scale = scale
        self.multiplier = multiplier
        self.metadata = metadata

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
        if self.metadata is not None:
            self.metadata._set_fields(unit, udef.getModel())
        return unit


# UnitDefinition.definition has historically used libSBML's UnitKind_t integer
# values for built-ins. Preserve those values in saved definitions regardless
# of the installed backend. The parity test checks every entry and both L3
# versions against libSBML.
_KIND_NAMES = (
    "ampere",
    "avogadro",
    "becquerel",
    "candela",
    "Celsius",
    "coulomb",
    "dimensionless",
    "farad",
    "gram",
    "gray",
    "henry",
    "hertz",
    "item",
    "joule",
    "katal",
    "kelvin",
    "kilogram",
    "liter",
    "litre",
    "lumen",
    "lux",
    "meter",
    "metre",
    "mole",
    "newton",
    "ohm",
    "pascal",
    "radian",
    "second",
    "siemens",
    "sievert",
    "steradian",
    "tesla",
    "volt",
    "watt",
    "weber",
)
_KIND_IDS = {name.lower(): i for i, name in enumerate(_KIND_NAMES)}
_L3_KINDS = frozenset(_KIND_NAMES) - {"liter", "meter", "Celsius"}


def _is_l3_kind(kind: str, version: int) -> bool:
    """Check a canonical literal kind for the strict Level 3 writer."""
    return kind in _L3_KINDS or (version == 1 and kind == "Celsius")


def _pint_kind(name: str) -> str | None:
    """Map Pint spellings to canonical SBML kinds."""
    kind = {"meter": "metre", "liter": "litre", "degree_Celsius": "Celsius"}.get(
        name, name
    )
    return kind if kind.lower() in _KIND_IDS else None


class UnitDefinition(Sbase):
    """Unit.

    Corresponds to the information in the libsbml.UnitDefinition.
    """

    _hint_sbo_term: ClassVar[bool] = False

    #: the unit definitions of a model live in a namespace of their own, which
    #: comp names by `comp:unitRef`, see `Sbase._port_reference`
    _port_reference: ClassVar[Literal["idRef", "unitRef", "metaIdRef"]] = "unitRef"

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
        if isinstance(self.definition, int) and 0 <= self.definition < len(_KIND_NAMES):
            name = _KIND_NAMES[self.definition].upper()
            return f"UnitDefinition({self.sid!r}, libsbml.UNIT_KIND_{name})"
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
        if core is not None and isinstance(self.definition, str):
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

        magnitude, terms = quantity.to_tuple()
        units: list[Unit] = []
        for name, power in terms:
            _, base, _ = ureg.parse_unit_name(name)[0]
            exponent = float(cast(float, power))
            kind = _pint_kind(base)
            source = Q_(1, name)
            if kind is not None:
                # Pint owns prefix resolution, including user-defined prefixes.
                multiplier = float(source.to(base).magnitude)
            elif base == "molar":
                # Older native wheels do not expand molar concentrations.
                units.append(
                    Unit(
                        "mole", exponent, multiplier=float(source.to("molar").magnitude)
                    )
                )
                units.append(Unit("litre", -exponent))
                continue
            else:
                converted = source.to_base_units()
                kind = _pint_kind(str(converted.units))
                if kind is None:
                    raise ValueError(
                        f"Unit '{converted.units}' in definition "
                        f"'{self.definition}' could not be converted to SBML."
                    )
                multiplier = float(converted.magnitude)
            units.append(Unit(kind, exponent, multiplier=multiplier))

        if not units:
            return [Unit("dimensionless", multiplier=float(magnitude))]

        # SBML raises each multiplier to its signed exponent. Only the
        # expression's overall magnitude needs the corresponding root.
        first = units[0]
        try:
            first.multiplier *= math.pow(magnitude, 1.0 / first.exponent)
        except (ValueError, OverflowError, ZeroDivisionError):
            first.multiplier = math.nan
        if not math.isfinite(first.multiplier) or first.multiplier == 0:
            raise ValueError(
                f"The magnitude '{magnitude}' of unit definition "
                f"'{self.definition}' cannot be carried by the "
                f"unit '{terms[0][0]}' with exponent '{first.exponent}'."
            )
        return units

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


class _UnitOptions(TypedDict, total=False):
    """Optional fields shared with an explicit UnitDefinition."""

    units: list[Unit] | None
    name: str | None
    sboTerm: str | None
    metaId: str | None
    annotations: OptionalAnnotationsType
    notes: str | Notes | None
    keyValuePairs: list[KeyValuePair] | None
    port: Any
    replacedBy: Any | None


@dataclass
class _UnitDeclaration:
    """Bind the class attribute name once and expose a typed reference."""

    definition: str | None
    options: _UnitOptions
    _value: UnitDefinition = field(init=False, repr=False)

    def __set_name__(self, owner: type, sid: str) -> None:
        if hasattr(self, "_value"):
            raise TypeError("Use a separate unit() declaration for each unit ID.")
        self._value = UnitDefinition(sid, self.definition, **self.options)

    def __get__(self, instance: object, owner: type) -> UnitDefinition:
        return self._value


def unit(
    definition: str | None = None, **options: Unpack[_UnitOptions]
) -> _UnitDeclaration:
    """Declare a unit on a Units subclass using the attribute name as its ID.

    Use `mmole = unit()` to use the ID as the expression as well, or
    `mM = unit("mmole/litre")` for a different expression. Class access returns
    a UnitDefinition. Pass the same optional fields as on UnitDefinition,
    including `units`, `name`, `notes`, `annotations` and `port`.
    """
    return _UnitDeclaration(definition, options)


def _base_unit(
    sid: str, *, name: str | None = None, kind: str | None = None
) -> UnitDefinition:
    """Build a standard unit reference without loading a document backend."""
    return UnitDefinition(sid, _KIND_IDS[kind or sid], name=name or sid)


class Units:
    """Base class for reusable unit definitions."""

    def __init_subclass__(cls) -> None:
        """Bind string expressions to IDs before the first reference to a unit."""
        super().__init_subclass__()
        for sid, value in vars(cls).items():
            if isinstance(value, str) and not sid.startswith("__"):
                setattr(cls, sid, UnitDefinition(sid, value))

    dimensionless = _base_unit("dimensionless")
    ampere = _base_unit("ampere")
    becquerel = _base_unit("becquerel")
    candela = _base_unit("candela")
    degree_Celsius = _base_unit("degree_Celsius", kind="celsius")
    coulomb = _base_unit("coulomb")
    farad = _base_unit("farad")
    gram = _base_unit("gram")
    gray = _base_unit("gray")
    hertz = _base_unit("hertz")
    item = _base_unit("item")
    kelvin = _base_unit("kelvin")
    kilogram = _base_unit("kilogram")
    liter = _base_unit("litre", name="liter")
    litre = _base_unit("litre", name="liter")
    meter = _base_unit("metre", name="meter")
    metre = _base_unit("metre")
    mole = _base_unit("mole")
    newton = _base_unit("newton")
    ohm = _base_unit("ohm")
    second = _base_unit("second")
    volt = _base_unit("volt")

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

    # Pint 0.25 uses the micro sign where newer Pint and Rust use Greek mu.
    unit = f"{term.units:~}".replace("\N{MICRO SIGN}", "\N{GREEK SMALL LETTER MU}")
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

    Returns None for a missing input and "-" for an empty unit definition.

    :param udef: unit definition which is to be converted to string
    """
    if udef is None:
        return None

    ud: libsbml.UnitDefinition
    if isinstance(udef, str):
        # check for internal unit
        if udef.lower() in _KIND_IDS:
            return _SHORT_NAMES.get(udef, udef)
        if model is None:
            raise ValueError(
                f"A model is required to resolve the unit definition '{udef}'."
            )
        ud = model.getUnitDefinition(udef)
    else:
        ud = udef

    if not ud:
        return "-"

    formatter = getattr(current_core(), "format_unit", None)
    if formatter is not None:
        factors = [
            {
                "kind": libsbml.UnitKind_toString(u.getKind()),
                "multiplier": u.getMultiplier(),
                "scale": u.getScale(),
                "exponent": u.getExponentAsDouble(),
            }
            for u in ud.getListOfUnits()
        ]
        return formatter(factors, format)

    # Compatibility with older wheels and explicitly selected Python mode.
    if format not in ("str", "latex"):
        raise ValueError
    latex = format == "latex"
    numerator: list[str] = []
    denominator: list[str] = []
    for unit in ud.getListOfUnits():
        exponent = unit.getExponentAsDouble()
        if exponent == 0:
            continue
        term = _unit_term_to_string(
            unit.getMultiplier() * 10 ** unit.getScale(),
            libsbml.UnitKind_toString(unit.getKind()),
        )
        if not term:
            continue
        if abs(exponent) != 1:
            term = f"{_group(term, '(', ')')}^{abs(exponent):g}"
        (numerator if exponent > 0 else denominator).append(term)
    product = " \\cdot " if latex else "*"
    brackets = ("\\left(", "\\right)") if latex else ("(", ")")
    for group in (numerator, denominator):
        if len(group) > 1 or (not latex and denominator):
            group[:] = [_group(term, *brackets) for term in group]
    top = product.join(numerator) or "1"
    if not denominator:
        return "-" if top == "1" else top
    bottom = (product if latex else "/").join(denominator)
    return f"\\frac{{{top}}}{{{bottom}}}" if latex else f"{top}/{bottom}"
