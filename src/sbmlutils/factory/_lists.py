"""Names of SBML containers whose own SBase fields survive factory edits."""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import TYPE_CHECKING, Any

from sbmlutils._libsbml import libsbml

if TYPE_CHECKING:
    from ._core import Sbase

# These lists can appear on many kinds of elements. They are read alongside
# the element's other package fields, without resolving a global identifier.
OWNER_LISTS = {
    "distrib:listOfUncertainties",
    "distrib:listOfUncertParameters",
    "comp:listOfReplacedElements",
}

# List name -> owning factory collection. The model also carries the two
# document lists, just as it carries their model definitions.
LIST_OWNERS = {
    "listOfUnitDefinitions": "",
    "listOfFunctionDefinitions": "",
    "listOfCompartments": "",
    "listOfSpecies": "",
    "listOfParameters": "",
    "listOfInitialAssignments": "",
    "listOfRules": "",
    "listOfConstraints": "",
    "listOfReactions": "",
    "listOfEvents": "",
    "listOfUnits": "units",
    "listOfReactants": "reactions",
    "listOfProducts": "reactions",
    "listOfModifiers": "reactions",
    "listOfLocalParameters": "reactions",
    "listOfEventAssignments": "events",
    "fbc:listOfGeneProducts": "",
    "fbc:listOfObjectives": "",
    "fbc:listOfUserDefinedConstraints": "",
    "fbc:listOfFluxObjectives": "objectives",
    "fbc:listOfUserDefinedConstraintComponents": "user_defined_constraints",
    "comp:listOfPorts": "",
    "comp:listOfSubmodels": "",
    "comp:listOfDeletions": "submodels",
    "comp:listOfModelDefinitions": "",
    "comp:listOfExternalModelDefinitions": "",
    "layout:listOfLayouts": "",
}

_DOCUMENT_LISTS = {"comp:listOfModelDefinitions", "comp:listOfExternalModelDefinitions"}

type _Pending = list[tuple[libsbml.SBase, Sbase, libsbml.Model | None]]
_replacements = ContextVar[_Pending | None]("list_of_replaced_elements", default=None)


@contextmanager
def collect_replacement_lists() -> Generator[None]:
    """Wait for libSBML to create replacement lists when adding their first child."""
    pending: _Pending = []
    token = _replacements.set(pending)
    try:
        yield
        for owner, fields, model in pending:
            fields._set_fields(list_object(owner, "comp:listOfReplacedElements"), model)
    finally:
        _replacements.reset(token)


def write_list_fields(
    owner: libsbml.SBase, tag: str, fields: Sbase, model: libsbml.Model | None
) -> None:
    """Apply fields to this owner's list in the current document."""
    if (
        tag == "comp:listOfReplacedElements"
        and (pending := _replacements.get()) is not None
    ):
        pending.append((owner, fields, model))
        return
    fields._set_fields(list_object(owner, tag), model)


def list_object(owner: libsbml.SBase, tag: str) -> libsbml.ListOf:
    """Get the existing list on this object, its package plugin or its document."""
    target: Any = owner
    if tag not in LIST_OWNERS and tag not in OWNER_LISTS:
        raise ValueError(f"Unknown SBML list '{tag}'")
    if tag in _DOCUMENT_LISTS:
        target = owner.getSBMLDocument()
    package, _, name = tag.rpartition(":")
    method = "getListOf" + name.removeprefix("listOf")
    if package and not hasattr(target, method):
        target = target.getPlugin(package)
    getter = getattr(target, method, None)
    group = getter() if getter is not None else None
    if group is None:
        raise ValueError(f"Cannot write {tag} on {owner.getElementName()}")
    return group
