"""Metadata and annotation of SBML models.

The annotation data structures themselves are provided by
[pymetadata](https://github.com/matthiaskoenig/pymetadata): the MIRIAM
qualifiers `BQB` and `BQM` and the terms of the systems biology ontology `SBO`
are re-exported here, so that a model definition only has to import from
`sbmlutils`.
"""

from pymetadata.core.miriam import BQB, BQM
from pymetadata.ontologies import PBPKO, SBO

__all__ = [
    "BQB",
    "BQM",
    "PBPKO",
    "SBO",
]


def _require_tables(*, excel: bool = False) -> None:
    """Explain how to install the optional annotation table readers."""
    from importlib.util import find_spec

    if find_spec("pandas") is None or (excel and find_spec("openpyxl") is None):
        raise ImportError("Annotation tables require 'sbmlutils[tables]'.")
