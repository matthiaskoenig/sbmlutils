"""Convert between Antimony and SBML using a shared libAntimony session."""

import logging
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from threading import RLock
from types import ModuleType

from sbmlutils.io.files import is_file, is_xml_source

logger = logging.getLogger(__name__)
_lock = RLock()


@contextmanager
def _antimony_session() -> Generator[ModuleType]:
    """Load Antimony on demand and release loaded models after conversion.

    Loading and extracting a model must share a lock: another load changes
    the active model. Applications using Antimony directly must coordinate
    that access themselves or use separate processes.
    """
    with _lock:
        try:
            import antimony
        except ModuleNotFoundError as error:
            if error.name != "antimony":
                raise
            raise ImportError(
                "Install 'sbmlutils[antimony]' for Antimony conversion."
            ) from error

        antimony.clearPreviousLoads()
        try:
            yield antimony
        finally:
            antimony.clearPreviousLoads()


def _looks_like_file_name(source: str) -> bool:
    """Check if a string which names no existing file was meant as a file name.

    A single line without `;` and with a suffix (`model.ant`) is no antimony.
    """
    text = source.strip()
    return (
        bool(text) and "\n" not in text and ";" not in text and bool(Path(text).suffix)
    )


def antimony_to_sbml(
    source: Path | str,
) -> str:
    """Parse antimony model to SBML string.

    The source is routed by its type: a `Path` is always an antimony file. A `str`
    is the path of an antimony file if it names an existing file, otherwise it is
    antimony content. A string is never classified by its content, so a path
    containing "model" is a file and antimony without the `model` keyword is content.

    Args:
        source: path to an antimony file, or antimony content.

    Returns:
        The SBML string.

    Raises:
        FileNotFoundError: if `source` is a `Path` which is not an existing file,
            or a `str` which looks like a file name (one line, no ';', with a
            suffix) and names no existing file.
        ValueError: if antimony cannot parse the source, with the antimony error.
    """
    with _antimony_session() as antimony:
        if isinstance(source, Path) or is_file(source):
            path = Path(source)
            if not path.is_file():
                raise FileNotFoundError(f"Antimony file does not exist: {path}")
            status: int = antimony.loadAntimonyFile(str(path))
        else:
            if _looks_like_file_name(source):
                raise FileNotFoundError(
                    f"Antimony file does not exist: {source} (a single line without "
                    "';' and with a suffix is taken as a file name, not as antimony)"
                )
            status = antimony.loadAntimonyString(source)

        # antimony returns -1 on failure, otherwise the index of the loaded module
        if status == -1:
            raise ValueError(f"Antimony error: {antimony.getLastError()}")

        return str(antimony.getSBMLString())


def sbml_to_antimony(source: Path | str) -> str:
    """Convert an SBML model to its antimony serialization.

    Args:
        source: Path to an SBML file or SBML string.

    Returns:
        The antimony string of the model.

    Raises:
        ValueError: If antimony cannot load the SBML.
    """
    with _antimony_session() as antimony:
        status: int
        if isinstance(source, str) and is_xml_source(source):
            status = antimony.loadSBMLString(source)
        else:
            status = antimony.loadSBMLFile(str(source))

        if status == -1:
            error: str = antimony.getLastError()
            logger.error("Antimony could not load the SBML: %s", error)
            raise ValueError(f"Antimony could not load the SBML: {error}")

        return str(antimony.getAntimonyString(None))
