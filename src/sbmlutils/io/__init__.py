"""Helper functions for input/output (IO)."""

from typing import TYPE_CHECKING, Any

from .antimony import antimony_to_sbml as antimony_to_sbml
from .antimony import sbml_to_antimony as sbml_to_antimony
from .exports import create_report as create_report
from .exports import export_ode as export_ode

__all__ = [
    "antimony_to_sbml",
    "create_report",
    "export_ode",
    "read_sbml",
    "sbml_to_antimony",
    "validate_sbml",
    "write_sbml",
]

if TYPE_CHECKING:
    from .sbml import read_sbml, validate_sbml, write_sbml


def __getattr__(name: str) -> Any:
    """Load the libSBML document API only when requested."""
    if name in {"read_sbml", "validate_sbml", "write_sbml"}:
        from . import sbml

        value = getattr(sbml, name)
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
