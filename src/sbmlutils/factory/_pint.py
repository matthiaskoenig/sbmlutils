"""Shared registry initialized by Python's import machinery on first use."""

from pint import UnitRegistry

ureg = UnitRegistry()
ureg.define("item = 1 dimensionless")
Q_ = ureg.Quantity
