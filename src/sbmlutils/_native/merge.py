"""Merge portable definitions using the native Level 3 Core merger."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sbmlutils._native import _core

if TYPE_CHECKING:
    from sbmlutils.validation import ValidationOptions


def merge_documents(
    sources: Iterable[Mapping[str, Any] | Path | str],
    *,
    validate: bool = True,
    validation_options: ValidationOptions | None = None,
) -> str:
    """Combine plain Level 3 Core definitions into one SBML XML string.

    Pass an iterable of native build dictionaries, XML strings or file paths.
    Rust appends element lists in input order and takes model fields from the
    final definition. A repeated unit id keeps its first position and its last
    definition. Other duplicate ids are validation errors.

    Inputs must agree on SBML version and formula grammar. Package content and
    document extensions cannot be combined. Use Model.merge_definitions for
    Python factory objects and merge_sbml_files for hierarchical composition.

    Only the combined document is validated, so one input can refer to an
    object defined by another. No external models are resolved.
    """
    from sbmlutils.native import _checked_xml, _xml

    if isinstance(sources, (str, bytes, Path, Mapping)):
        raise TypeError("Pass an iterable of definitions, XML strings or paths.")
    core = _core()
    definitions: list[dict[str, Any]] = []
    for source in sources:
        if isinstance(source, Mapping):
            definitions.append(dict(source))
        elif isinstance(source, (Path, str)):
            definitions.append(core.decode(_xml(source)))
        else:
            raise TypeError("Expected a native definition, XML string or path.")
    xml: str = core.merge(definitions)
    return _checked_xml(xml, validate, validation_options, "Merged")
