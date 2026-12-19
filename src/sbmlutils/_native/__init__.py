"""Small import boundary for the optional Rust backend."""

from contextvars import ContextVar
from dataclasses import dataclass, field
from types import ModuleType


@dataclass
class Session:
    """Track which paths ran in this context."""

    core: ModuleType
    reads: int = 0
    writes: int = 0
    fallbacks: list[str] = field(default_factory=list)


active: ContextVar[Session | None] = ContextVar("sbmlutils_native", default=None)
