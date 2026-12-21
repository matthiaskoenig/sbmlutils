"""Validation of the annotations of a model against the registry."""

from __future__ import annotations

from collections.abc import Iterator
from itertools import chain
from pathlib import Path
from typing import TYPE_CHECKING

from pymetadata.core.annotation import RDFAnnotation
from pymetadata.core.miriam import BQB
from rich.table import Table
from rich.text import Text

from sbmlutils._native import current_session
from sbmlutils.console import console, path_text
from sbmlutils.metadata import _require_tables
from sbmlutils.native import _xml

if TYPE_CHECKING:
    import pandas as pd

_COLUMNS = ("id", "object", "name", "resource")


def _resources(source: Path | str) -> Iterator[dict[str, str]]:
    """Read direct CV resources using the active backend."""
    session = current_session()
    if session is not None:
        rows = session.core.annotation_resources(_xml(source))
        session.reads += 1
        yield from rows
        return

    # Keep the optional reference implementation available through use_python().
    from sbmlutils.io.sbml import read_sbml
    from sbmlutils.utils import all_elements

    doc = read_sbml(source)
    for element in chain((doc,), all_elements(doc)):
        if not element.isSetAnnotation():
            continue
        for term in element.getCVTerms():
            for index in range(term.getNumResources()):
                yield {
                    "id": element.getId(),
                    "object": type(element).__name__,
                    "name": element.getName(),
                    "resource": term.getResourceURI(index),
                }


def validate_sbml_annotations(source: Path | str) -> pd.DataFrame:
    """Validate annotations in a given SBML file.

    :param source: SBML to check
    :return: DataFrame of invalid annotations, which is printed as a table on
        the console of the package, see `sbmlutils.console`
    """
    _require_tables()
    import pandas as pd

    invalid_annotations = [
        row
        for row in _resources(source)
        if not RDFAnnotation(
            qualifier=BQB.IS, resource=row["resource"], validate=False
        ).validate()
    ]
    df = pd.DataFrame(invalid_annotations, columns=_COLUMNS)
    _print_invalid_annotations(source, invalid_annotations)
    return df


def _print_invalid_annotations(
    source: Path | str, invalid_annotations: list[dict[str, str]]
) -> None:
    """Print the result of an annotation validation as a table.

    Args:
        source: the validated SBML, a path is printed as a link
        invalid_annotations: one row per invalid annotation
    """
    location = (
        path_text(source)
        if isinstance(source, Path) or not str(source).lstrip().startswith("<")
        else Text("SBML string")
    )
    if not invalid_annotations:
        console.print(Text.assemble(("annotations valid", "bold green"), " ", location))
        return

    table = Table(
        title=Text.assemble(
            (f"{len(invalid_annotations)} invalid annotation(s)", "bold red"),
            " in ",
            location,
        ),
        title_justify="left",
    )
    for column in _COLUMNS:
        table.add_column(column, overflow="fold")
    for row in invalid_annotations:
        table.add_row(*(Text(row[column]) for column in _COLUMNS))
    console.print(table)
