"""Diagnostic ratios in the flattened whole-body ICG example."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from examples.icg.factory import create_models


def test_infusion_ratios(tmp_path: Path) -> None:
    """Check zero concentration and positive concentrations during infusion."""
    flat_path = create_models(tmp_path)["icg_body_flat"]["path"]
    simulation = """
import json
import sys

import roadrunner

model = roadrunner.RoadRunner(sys.argv[1])
model["Ri_icg"] = 1.0
columns = ["[Car_icg]", "[Chv_icg]", "[Cve_icg]", "ER_icg", "CLinfusion_icg", "Mr_icg"]
print(json.dumps(model.simulate(0, 1, 2, columns).tolist()))
"""
    output = subprocess.check_output(
        [sys.executable, "-c", simulation, flat_path], text=True, timeout=60
    )
    initial, final = json.loads(output)
    assert initial[:5] == [0.0] * 5
    arterial, hepatic, venous, extraction, clearance, mass = final
    assert arterial > 0
    assert venous > 0
    assert extraction == pytest.approx((arterial - hepatic) / arterial)
    assert clearance == pytest.approx(1.0 / mass / venous, rel=1e-10)
