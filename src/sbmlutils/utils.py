"""Utility functions."""

import hashlib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import libsbml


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


def create_metaid(sbase: libsbml.SBase) -> str:
    """Create a globally unique meta id.

    Meta ids are required to store annotations on elements.
    """
    return f"meta_{create_hash_id(sbase)}"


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
