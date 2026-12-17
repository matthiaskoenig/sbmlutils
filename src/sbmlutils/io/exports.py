"""Write ODE source files and portable reports from SBML."""

from collections.abc import Iterable
from pathlib import Path

from sbmlutils.io.files import check_output_path, is_file


def export_ode(
    source: Path | str | bytes, output: Path | str, *, fmt: str | None = None
) -> Path:
    """Write equations or executable code with sbmlsim-core.

    Pass SBML XML, bytes or a trusted file path. The destination suffix selects
    the format, for example `.md` for Markdown or `.py` for Python. Set `fmt`
    to select the format explicitly. Return the path written by the backend.
    """
    if isinstance(source, Path) or (isinstance(source, str) and is_file(source)):
        check_output_path(Path(source), Path(output))
    from sbmlsim_core import OdeSystem

    return OdeSystem.from_sbml(source).write(output, fmt=fmt)


def create_report(
    source: Path | str,
    output: Path | str | None = None,
    *,
    companions: Iterable[Path | str] = (),
) -> Path:
    """Write a standalone SBML4Humans HTML report and return its path.

    Supply a model or COMBINE archive path. The default destination uses the
    same stem with an HTML suffix. Include external model files in `companions`.
    The report embeds the input files and does not start a server or browser.
    """
    target = Path(output) if output is not None else Path(source).with_suffix(".html")
    companions = tuple(companions)
    for path in (source, *companions):
        check_output_path(Path(path), target)
    from sbml4humans import report

    return report(source, target, companions=companions)
