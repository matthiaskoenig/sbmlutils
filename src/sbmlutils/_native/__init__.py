"""Small import boundary for the Rust backend."""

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
    allow_fallback: bool = True

    def fallback(self, reason: str) -> None:
        """Report a delegated operation or reject it before executing it."""
        self.fallbacks.append(reason)
        if not self.allow_fallback:
            raise ValueError(f"Rust fallback disabled: {reason}")


active: ContextVar[Session | Literal["auto"] | None] = ContextVar(
    "sbmlutils_native", default="auto"
)


def _core() -> ModuleType:
    """Use standalone bindings when installed, otherwise the simulation wheel."""
    for name in ("sbmlutils_core", "sbmlsim_core"):
        try:
            module = import_module(name)
        except ModuleNotFoundError as error:
            if error.name != name:
                raise
            continue
        core = module if name != "sbmlsim_core" else getattr(module, "sbml", None)
        if (
            isinstance(core, ModuleType)
            and getattr(core, "CONTRACT", None) == "sbmlutils/1"
            and hasattr(core, "decode_document")
            and hasattr(core, "Document")
            and hasattr(core, "annotation_resources")
        ):
            return core
    raise ImportError("Install sbmlsim-core>=0.102.0 or sbmlutils-core>=0.5.0")


@cache
def _automatic() -> ModuleType | None:
    """Discover the provider once, without retaining models or diagnostics."""
    try:
        return _core()
    except (ImportError, OSError):
        return None


def current_session() -> Session | None:
    """Keep automatic fallback records local to a single call."""
    session = active.get()
    if session != "auto":
        return session
    core = _automatic()
    return Session(core) if core is not None else None


def current_core() -> ModuleType | None:
    """Resolve expression parsers without allocating a session per expression."""
    session = active.get()
    if session == "auto":
        return _automatic()
    return session.core if session is not None else None
