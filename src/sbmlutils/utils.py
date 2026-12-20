"""Utility functions."""

from __future__ import annotations

import hashlib
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sbmlutils._libsbml import libsbml

if TYPE_CHECKING:
    from sbmlutils.factory import Document


def contained_path(output_dir: Path, location: str) -> Path:
    """Resolve an output filename below its directory, rejecting escapes.

    Existing symlinks are resolved too, so they cannot redirect a write out
    of the output directory.
    """
    root = output_dir.resolve()
    path = (root / location).resolve()
    if not path.is_relative_to(root) or path == root:
        raise ValueError(
            f"The location '{location}' is outside of the output directory "
            f"'{output_dir}'."
        )
    return path


class FrozenClass:
    """FrozenClass.

    After freezing no additional attributes can be added.
    """

    __isfrozen: bool = False

    def __setattr__(self, key: str, value: Any) -> None:
        """Attribute setter."""
        if self.__isfrozen and not hasattr(self, key):
            raise AttributeError(
                f"{self} is a frozen class, no new attributes. But "
                f"trying to set `{key} = {value}`."
            )
        object.__setattr__(self, key, value)

    def _freeze(self) -> None:
        self.__isfrozen = True


def _existing_metaids(source: Document | libsbml.SBMLDocument) -> Iterator[str]:
    """Reserve explicit IDs even on elements that have yet to be serialized."""
    from sbmlutils.factory.model import Document

    if not isinstance(source, Document):
        if source.isSetMetaId():
            yield source.getMetaId()
        for element in all_elements(source):
            if element.isSetMetaId():
                yield element.getMetaId()
        return

    from sbmlutils.factory.core_elements import Reaction
    from sbmlutils.factory.model import _iter_sbases_with_model

    for obj, _ in _iter_sbases_with_model(source):
        if obj.metaId:
            yield obj.metaId
        # A SpeciesReference is a dataclass outside the Sbase hierarchy.
        if isinstance(obj, Reaction):
            equation = obj.equation
            for refs in (equation.reactants, equation.products, equation.modifiers):
                for ref in refs:
                    if ref.metaId:
                        yield ref.metaId


@dataclass
class _MetaIds:
    """One reservation table per write, populated only for generated IDs."""

    source: Document | libsbml.SBMLDocument
    written: set[str] = field(default_factory=set)
    reserved: set[str] | None = None
    next_suffix: dict[str, int] = field(default_factory=dict)

    def allocate(self, preferred: str) -> str:
        if self.reserved is None:
            self.reserved = set(_existing_metaids(self.source))
        candidate = preferred
        suffix = self.next_suffix.get(preferred, 1)
        while candidate in self.reserved or candidate in self.written:
            candidate = f"{preferred}_{suffix}"
            suffix += 1
        if candidate != preferred:
            self.next_suffix[preferred] = suffix
        self.written.add(candidate)
        return candidate


_metaids: ContextVar[_MetaIds | None] = ContextVar("sbmlutils_metaids", default=None)


@contextmanager
def metaid_scope(source: Document | libsbml.SBMLDocument) -> Generator[None]:
    """Keep generated RDF subject IDs unique within a single document."""
    token = _metaids.set(_MetaIds(source))
    try:
        yield
    finally:
        _metaids.reset(token)


def register_metaid(value: str) -> None:
    """Reject duplicate explicit IDs before writing an ambiguous RDF graph."""
    scope = _metaids.get()
    if scope is not None:
        if value in scope.written:
            raise ValueError(f"Duplicate SBML metaid '{value}'")
        scope.written.add(value)


def allocate_metaid(preferred: str) -> str:
    """Choose a deterministic unused metaid in the current write scope."""
    scope = _metaids.get()
    return scope.allocate(preferred) if scope is not None else preferred


def create_metaid(sbase: libsbml.SBase) -> str:
    """Create a globally unique meta id.

    Meta ids are required to store annotations on elements.
    """
    preferred = f"meta_{create_hash_id(sbase)}"
    if _metaids.get() is None and (doc := sbase.getSBMLDocument()) is not None:
        return _MetaIds(doc).allocate(preferred)
    return allocate_metaid(preferred)


def create_hash_id(sbase: libsbml.SBase) -> str:
    """Use the element's own id or hash its complete XML, including math."""
    # getId() on an assignment rule returns the target variable's id.
    if sid := sbase.getIdAttribute():
        return sid
    return hashlib.md5(
        sbase.toSBML().encode("utf-8"), usedforsecurity=False
    ).hexdigest()


def all_elements(sbase: libsbml.SBase) -> Iterator[libsbml.SBase]:
    """Yield every element below an element, in the order of `getListOfAllElements`.

    `getListOfAllElements` returns a linked list, and libsbml answers the
    python iteration over it with `get(i)`, which walks the list from its head
    every time: iterating the 115925 elements of Recon3D that way takes 13 s
    instead of 0.2 s. The list is therefore consumed from its head with
    `remove(0)`, which takes constant time. The list owns none of its elements,
    removing one from it leaves the document unchanged.

    Args:
        sbase: the element, e.g. a document or a model, whose elements are walked

    Yields:
        every element below `sbase`, not `sbase` itself
    """
    elements: libsbml.SBaseList = sbase.getListOfAllElements()
    while elements.getSize():
        yield elements.remove(0)
