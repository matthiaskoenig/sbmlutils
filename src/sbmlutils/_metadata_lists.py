"""Lazy mutable metadata shared by factory elements and species references."""

from typing import Any


# A falsy, immutable marker passed only from readers to constructors. An
# explicit None or list supplied by a caller must retain its identity.
class _ParsedEmpty(tuple[()]):
    pass


PARSED_EMPTY: Any = _ParsedEmpty()


class MetadataList:
    """Store lists under their public name so vars(), copying and pickling work.

    A missing entry represents an empty list. Writers inspect the stored value
    directly to avoid materializing metadata while checking for content.
    """

    def __init__(self, name: str) -> None:
        self.name = name

    def __get__(self, instance: object | None, owner: type) -> Any:
        if instance is None:
            return None
        # A non-data descriptor is only called on the first read. Subsequent
        # reads and assignments go directly to the instance dictionary.
        return instance.__dict__.setdefault(self.name, [])


def copy_with_metadata[T](obj: T) -> T:
    """Shallow copies share even the lists that have not been accessed yet."""
    for name in ("annotations", "keyValuePairs", "uncertainties"):
        getattr(obj, name, None)
    clone = type(obj).__new__(type(obj))
    vars(clone).update(vars(obj))
    # A subclass can add slots alongside the public metadata dictionary.
    state = object.__getstate__(obj)
    if isinstance(state, tuple):
        for name, value in state[1].items():
            object.__setattr__(clone, name, value)
    return clone
