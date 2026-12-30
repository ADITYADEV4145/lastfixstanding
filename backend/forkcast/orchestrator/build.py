from __future__ import annotations

from pathlib import Path

from .engine import EngineParts, ForkcastEngine
from .store import Store


def build_engine(
    data_dir: Path, parts: EngineParts, *, store: Store | None = None
) -> ForkcastEngine:
    """Put the engine together. The caller awaits `start()` before serving and `close()` after.

    Pass `store` when another part, such as a failure memory, has to share the database.
    """
    return ForkcastEngine(store or Store(data_dir / "forkcast.db"), data_dir, parts)
