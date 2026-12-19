"""Shared registry initialized by Python's import machinery on first use."""

from pint import UnitRegistry

ureg = UnitRegistry()
# Pint 0.25.3 cannot resolve an explicit "dimensionless" in a definition.
ureg.define("item = 1")
Q_ = ureg.Quantity
