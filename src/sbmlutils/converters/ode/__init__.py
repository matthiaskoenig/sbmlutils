"""Deprecated import aliases for the shared Rust equation generator.

Use ``from sbmlsim_core import OdeSystem``. The former ``system`` and ``formats``
import paths remain aliases of ``sbmlsim_core.ode``; mathematical analysis,
printers and templates have one implementation in the shared core.

sbmlsim-core 0.60.0 renamed ``FORMATS`` and ``Format`` to ``ODE_FORMATS`` and
``OdeFormat`` and made ``render``, ``render_template`` and ``write`` methods of
``OdeSystem``; the names of this module keep the former API on top of them.
"""

import sys
import warnings
from pathlib import Path

from sbmlsim_core import ode as _ode
from sbmlsim_core.ode import ODE_FORMATS, OdeFormat, OdeSystem

warnings.warn(
    "sbmlutils.converters.ode is deprecated; import from sbmlsim_core instead.",
    DeprecationWarning,
    stacklevel=2,
)

__all__ = ["FORMATS", "Format", "OdeSystem", "render", "render_template", "write"]

#: the formats of the generator, `sbmlsim_core.ode.ODE_FORMATS`
FORMATS = ODE_FORMATS
#: a format of the generator, `sbmlsim_core.ode.OdeFormat`
Format = OdeFormat


def render(system: OdeSystem, fmt: str, **options: object) -> str:
    """Render the system in a format, `OdeSystem.render`.

    Args:
        system: the system of equations
        fmt: the name of the format, a key of `FORMATS`
        **options: the options of the format

    Returns:
        the rendered text
    """
    return system.render(fmt, **options)


def render_template(
    system: OdeSystem, template: Path | str, fmt: str = "python", **options: object
) -> str:
    """Render the system with a template, `OdeSystem.render_template`.

    Args:
        system: the system of equations
        template: the path of the template
        fmt: the name of the format whose printer fills the template
        **options: the options of the format

    Returns:
        the rendered text
    """
    return system.render_template(template, fmt, **options)


def write(
    system: OdeSystem, path: Path | str, fmt: str | None = None, **options: object
) -> Path:
    """Write the system to a file, `OdeSystem.write`.

    Args:
        system: the system of equations
        path: the file to write
        fmt: the name of the format, else derived from the suffix of `path`
        **options: the options of the format

    Returns:
        the path of the written file
    """
    return system.write(path, fmt, **options)


sys.modules[__name__ + ".system"] = _ode
sys.modules[__name__ + ".formats"] = _ode
system = _ode
formats = _ode
