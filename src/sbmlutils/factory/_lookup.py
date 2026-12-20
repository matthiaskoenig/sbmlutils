"""Ordered model collections with lazy indexes over their current SIds."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from typing import Any, Self, SupportsIndex, TypeVar, overload
from weakref import ref

from ._core import Sbase


class _Index[T: Sbase]:
    """A list owns its index. Shared elements can invalidate several indexes."""

    def __init__(self) -> None:
        self.entries: dict[str, T | None] = {}
        self.count = 0

    def invalidate(self) -> None:
        self.entries.clear()
        self.count = 0

    def add(self, element: T) -> None:
        # Watch unnamed elements too, since they may acquire an SId later.
        watchers = element._sid_indexes
        if not watchers:
            element._sid_indexes = (ref(self),)
        elif not any(w() is self for w in watchers):
            element._sid_indexes = (
                *(w for w in watchers if w() is not None),
                ref(self),
            )
        sid = element.sid
        if sid:
            # Never silently choose between two objects with the same SId.
            self.entries[sid] = None if sid in self.entries else element
        self.count += 1


T = TypeVar("T", bound=Sbase)


class SIdList(list[T]):
    """A list of factory objects with lookup by SId and interactive completion.

    Integer indices, slices and list methods work as usual. String keys and
    attributes return the original element. Use brackets for SIds that match
    list attributes. Ambiguous SIds raise ValueError on lookup.
    """

    __slots__ = ("_index",)

    _index: _Index[T] | None

    def __init__(self, items: Iterable[T] = ()) -> None:
        """Create an independent list, sharing the elements."""
        self._index = None
        super().__init__(items)

    def __reduce_ex__(
        self, protocol: SupportsIndex, /
    ) -> tuple[type[Self], tuple[()], None, Iterator[T]]:
        """Copies and pickles rebuild their own indexes on demand."""
        return type(self), (), None, iter(self)

    def _entries(self) -> dict[str, T | None]:
        index = self._index
        if index is None:
            index = self._index = _Index()
        # Append, extend and += only add a suffix, even for partial writes
        # from a generator that raises. Index just that suffix on demand.
        if index.count < len(self):
            for i in range(index.count, len(self)):
                index.add(list.__getitem__(self, i))
        return index.entries

    def __contains__(self, value: object, /) -> bool:
        """Check SId membership for strings and list membership for objects."""
        if isinstance(value, str):
            return value in self._entries()
        return super().__contains__(value)

    def _ipython_key_completions_(self) -> list[str]:
        """Offer bracket completion, including SIds that match list methods."""
        return sorted(self._entries())

    def get(self, sid: str) -> T | None:
        """Look up an SId, returning None for a missing element."""
        entries = self._entries()
        value = entries.get(sid)
        if value is None and sid in entries:
            raise ValueError(f"Ambiguous SId '{sid}' in collection.")
        return value

    @overload
    def __getitem__(self, key: SupportsIndex | str, /) -> T: ...

    @overload
    def __getitem__(self, key: slice, /) -> list[T]: ...

    def __getitem__(self, key: SupportsIndex | str | slice, /) -> T | list[T]:
        """Get an element by SId or position, or a slice by position."""
        if isinstance(key, str):
            element = self.get(key)
            if element is None:
                raise KeyError(key)
            return element
        return super().__getitem__(key)

    def __getattr__(self, name: str) -> T:
        """Expose SIds as attributes without shadowing list methods."""
        if not name.startswith("__") and (element := self.get(name)) is not None:
            return element
        raise AttributeError(name)

    def __dir__(self) -> list[str]:
        """Include current SIds in interactive completion."""
        return sorted(set(super().__dir__()).union(self._entries()))

    @overload
    def __setitem__(self, key: SupportsIndex, value: T, /) -> None: ...

    @overload
    def __setitem__(self, key: slice, value: Iterable[T], /) -> None: ...

    def __setitem__(self, key: Any, value: Any, /) -> None:
        """Replace one or more elements."""
        super().__setitem__(key, value)
        self._index = None

    def __delitem__(self, key: SupportsIndex | slice, /) -> None:
        """Remove one or more elements."""
        super().__delitem__(key)
        self._index = None

    def insert(self, index: SupportsIndex, value: T, /) -> None:
        """Insert an element."""
        super().insert(index, value)
        self._index = None

    def pop(self, index: SupportsIndex = -1, /) -> T:
        """Remove and return an element."""
        element = super().pop(index)
        self._index = None
        return element

    def remove(self, value: T, /) -> None:
        """Remove the first matching element."""
        super().remove(value)
        self._index = None

    def clear(self) -> None:
        """Remove all elements."""
        super().clear()
        self._index = None

    def reverse(self) -> None:
        """Reverse the list, including any unindexed suffix."""
        super().reverse()
        self._index = None

    def sort(
        self, *, key: Callable[[T], Any] | None = None, reverse: bool = False
    ) -> None:
        """Rebuild after sorting, including a partial sort that raised."""
        try:
            super().sort(key=key, reverse=reverse)  # ty: ignore[no-matching-overload]
        finally:
            self._index = None

    def __imul__(self, count: SupportsIndex, /) -> Self:
        """Repeat the elements in place."""
        super().__imul__(count)
        self._index = None
        return self


class _OptionalCollection[T: Sbase]:
    """Wrap a replacement list and preserve the distinction between None and []."""

    def __set_name__(self, owner: type, name: str) -> None:
        self.name = name

    def __get__(self, instance: object, owner: type) -> SIdList[T] | None:
        if instance is None:
            raise AttributeError(self.name)
        return vars(instance)[self.name]

    def __set__(self, instance: object, value: Iterable[T] | None) -> None:
        fields = vars(instance)
        if value is None:
            fields[self.name] = None
        elif fields.get(self.name) is not value:
            fields[self.name] = SIdList(value)


class _Collection[T: Sbase](_OptionalCollection[T]):
    """Expose a non-optional list for model fields that default to empty."""

    def __get__(self, instance: object, owner: type) -> SIdList[T]:
        if instance is None:
            raise AttributeError(self.name)
        return vars(instance)[self.name]

    def __set__(self, instance: object, value: Iterable[T] | None) -> None:
        super().__set__(instance, () if value is None else value)


class _Alias[T: Sbase]:
    """Singular spelling of a typed collection, including in-place operations."""

    def __init__(self, field: _Collection[T]) -> None:
        self.field = field

    def __get__(self, instance: object, owner: type) -> SIdList[T]:
        return self.field.__get__(instance, owner)

    def __set__(self, instance: object, value: list[T]) -> None:
        # Augmented assignment stores the original list back after mutating it.
        if value is not vars(instance)[self.field.name]:
            raise AttributeError(f"Assign to '{self.field.name}' to replace the list.")
