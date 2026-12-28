"""Run the examples which are scripts.

`test_examples.py` checks the model definitions. This module runs scripts that
use distributions, merge, annotate or simulate models. Each script runs in a temporary
working directory so its output stays out of the repository.

The examples which need network access are not run here.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

#: the root of the repository, `python -m examples.<module>` is run from here
REPO_DIR = Path(__file__).parent.parent.parent

#: examples which run without network access
SCRIPTS = [
    "examples.distrib.distrib_packages_examples",
    "examples.distrib.distrib_uncertainty",
    "examples.merge_models.merge_models",
    "examples.tiny.simulation",
    "examples.tutorial.minimal_model_annotations",
]


@pytest.mark.parametrize("module", SCRIPTS)
def test_example_script(module: str, tmp_path: Path) -> None:
    """Every example runs without an error and writes into the working directory."""
    if module == "examples.tiny.simulation":
        pytest.importorskip("roadrunner")
    # the examples print rich output; the child writes it as UTF-8 and it is
    # read as UTF-8, on Windows a pipe would otherwise use the ANSI code page
    env = dict(
        os.environ,
        PYTHONPATH=str(REPO_DIR),
        PYTHONIOENCODING="utf-8",
    )
    result = subprocess.run(
        [sys.executable, "-m", module],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert result.returncode == 0, result.stderr
    if module == "examples.tiny.simulation":
        figure = tmp_path / "tiny_example_roadrunner.png"
        assert figure.read_bytes().startswith(b"\x89PNG")
