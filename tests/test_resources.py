"""Check the model and archive catalogs shipped with sbmlutils."""

from pathlib import Path

import pytest

from sbmlutils.resources import ALL_SBML_PATHS, API_EXAMPLES_MODEL, API_EXAMPLES_OMEX


@pytest.mark.parametrize(
    "paths",
    [API_EXAMPLES_MODEL + API_EXAMPLES_OMEX, ALL_SBML_PATHS],
    ids=["examples", "models"],
)
def test_resource_catalog(paths: list[Path]) -> None:
    """Every entry exists and occurs only once within its catalog."""
    assert paths
    assert len(set(paths)) == len(paths)
    for path in paths:
        assert path.is_file(), path
