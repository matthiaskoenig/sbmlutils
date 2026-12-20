"""Access the optional reference implementation only when an operation needs it."""

from importlib import import_module
from importlib.util import find_spec
from typing import TYPE_CHECKING, Any


def available() -> bool:
    """Check for the Python bindings without importing the native library."""
    return find_spec("libsbml") is not None


if TYPE_CHECKING:
    import libsbml as libsbml
else:

    class _Reference:
        def __getattr__(self, name: str) -> Any:
            global libsbml
            try:
                libsbml = import_module("libsbml")
            except ModuleNotFoundError as error:
                if error.name != "libsbml":
                    raise
                raise ImportError(
                    "This operation requires the optional libSBML bindings. "
                    "Install 'sbmlutils[libsbml]' for reference checks, legacy "
                    "conversion and direct libSBML APIs."
                ) from error
            return getattr(libsbml, name)

    libsbml = _Reference()
