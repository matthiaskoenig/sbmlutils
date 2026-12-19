"""Small import boundary for the optional Rust backend."""

from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import cache
from importlib import import_module
from types import ModuleType
from typing import Literal


@dataclass
class Session:
    """Track which paths ran in this context."""

    core: ModuleType
    reads: int = 0
    writes: int = 0
    fallbacks: list[str] = field(default_factory=list)


active: ContextVar[Session | Literal["auto"] | None] = ContextVar(
    "sbmlutils_native", default="auto"
)


def _core(*, extended: bool = False) -> ModuleType:
    """Prefer the standalone engine, then the equivalent simulation bindings."""
    legacy = None
    for name in ("sbmlutils_core", "sbmlsim_core"):
        try:
            module = import_module(name)
        except ModuleNotFoundError as error:
            if error.name != name:
                raise
            continue
        core = module if name == "sbmlutils_core" else getattr(module, "sbml", None)
        if (
            not isinstance(core, ModuleType)
            or getattr(core, "CONTRACT", None) != "sbmlutils/1"
        ):
            continue
        if hasattr(core, "decode_document"):
            return core
        legacy = core
    if legacy is not None and not extended:
        return legacy
    raise ImportError(
        "Install sbmlutils-core 0.2 or newer or compatible sbmlsim-core bindings"
    )


@cache
def _automatic() -> ModuleType | None:
    """Discover the provider once, without retaining models or diagnostics."""
    try:
        return _core(extended=True)
    except (ImportError, OSError):
        return None


def current_session(*, automatic: bool = True) -> Session | None:
    """Keep automatic fallback records local to a single call."""
    session = active.get()
    if session != "auto":
        return session
    if not automatic:
        return None
    core = _automatic()
    return Session(core) if core is not None else None


def current_core() -> ModuleType | None:
    """Resolve expression parsers without allocating a session per expression."""
    session = active.get()
    if session == "auto":
        return _automatic()
    return session.core if session is not None else None
