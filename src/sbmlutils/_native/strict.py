"""Which strict construction checks are covered by the portable Core writer."""

import re
from itertools import chain

import libsbml

from sbmlutils import factory as f
from sbmlutils.factory._core import _sbo_term
from sbmlutils.factory.model import _iter_sbases_with_model
from sbmlutils.reaction_equation import SpeciesReference

# Exact types matter. A subclass may override create_sbml or report additional
# losses when setting fields, neither of which the portable schema can express.
_CORE = {
    f.Model,
    f.UnitDefinition,
    f.Parameter,
    f.Compartment,
    f.Species,
    f.Reaction,
    f.KineticLaw,
    f.LocalParameter,
    f.InitialAssignment,
    f.AssignmentRule,
    f.RateRule,
}


def _metadata_supported(element: f.Sbase | SpeciesReference) -> bool:
    if (
        element.notes
        or getattr(element, "_annotation_extra", None)
        or element.keyValuePairs
    ):
        return False
    if element.sboTerm is not None:
        # The portable writer encodes the numeric part. The libSBML setter
        # rejects a short spelling even if it denotes a valid integer.
        term = _sbo_term(element.sboTerm)
        return isinstance(term, str) and re.fullmatch(r"SBO:[0-9]{7}", term) is not None
    return True


def _simple_math(value: str | float | None) -> bool:
    # Let the Rust parser check ordinary infix syntax. Raw MathML, retained
    # parsed ASTs and calls with model-specific signatures need the full factory.
    if value is None or isinstance(value, int | float):
        return True
    return (
        type(value) is str
        and re.fullmatch(r"[a-zA-Z0-9_+*/^(). \t\r\n-]+", value) is not None
        and not re.search(r"[\w.]\s*\(", value)
    )


def supports_strict(document: f.Document) -> bool:
    """Check capabilities before native encoding can report hints or losses.

    The writer already declines implicit assignments, unknown targets, duplicate
    rules, invalid identifiers and version-specific attribute losses. Keep the
    remaining setter-dependent decisions on the reference path.
    """
    model = document.model
    if (
        document.sbml_level != 3
        or document.sbml_version not in (1, 2)
        or model.packages
        or model.strict is not None
        or model.layouts
        or (
            model.model_units is not None
            and type(model.model_units) is not f.ModelUnits
        )
    ):
        return False
    # Literal factors bypass the Rust expression parser. libSBML validates a
    # unit kind against the level/version and normalizes its spelling.
    for definition in model.units:
        for unit in definition.units or ():
            if (
                type(unit) is not f.Unit
                or not libsbml.UnitKind_isValidUnitKindString(
                    unit.kind, 3, document.sbml_version
                )
                or libsbml.UnitKind_toString(libsbml.UnitKind_forName(unit.kind))
                != unit.kind
            ):
                return False
    for element, _ in _iter_sbases_with_model(model):
        if (
            type(element) not in _CORE
            or element.port
            or element.uncertainties
            or element.replacedBy
            or not _metadata_supported(element)
        ):
            return False
        if isinstance(element, f.Species):
            if element.charge is not None or element.chemicalFormula is not None:
                return False
        elif isinstance(element, f.Reaction):
            if (
                element.lowerFluxBound
                or element.upperFluxBound
                or element.geneProductAssociation
            ):
                return False
            # SpeciesReference is a dataclass, outside the SBase walk.
            eq = element.equation
            if any(
                type(part) is not SpeciesReference or not _metadata_supported(part)
                for part in chain(eq.reactants, eq.products, eq.modifiers)
            ):
                return False
        elif (isinstance(element, f.KineticLaw) and not _simple_math(element.math)) or (
            isinstance(element, f.AssignmentRule | f.RateRule | f.InitialAssignment)
            and not _simple_math(element.value)
        ):
            return False
    return True
