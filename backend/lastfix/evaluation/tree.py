from __future__ import annotations

import hashlib
import os
import re
from functools import lru_cache
from pathlib import Path

SKIP_DIRS = frozenset(
    {".git", ".venv", "__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache"}
)
_DATABASE = re.compile(r"\.db(-wal|-shm|-journal)?$")


class UnsafeTreeError(Exception):
    pass


def source_files(root: Path) -> list[str]:
    """Relative paths of the application's source, bytewise sorted. Refuses symlinks."""
    found: list[str] = []
    for folder, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in [*dirs, *names]:
            path = Path(folder, name)
            if path.is_symlink():
                raise UnsafeTreeError(f"symbolic link at {path.relative_to(root)}")
        for name in names:
            if not name.endswith(".pyc") and not _DATABASE.search(name):
                found.append(Path(folder, name).relative_to(root).as_posix())
    return sorted(found, key=str.encode)


def tree_digest(root: Path) -> str:
    """SHA-256 of `sha256sum` output over the sorted source files.

    Any sandbox can reproduce it with coreutils; docs/EXPERIMENT_PROTOCOL.md has the command.
    """
    digest = hashlib.sha256()
    for name in source_files(root):
        content = hashlib.sha256((root / name).read_bytes()).hexdigest()
        digest.update(f"{content}  ./{name}\n".encode())
    return digest.hexdigest()


@lru_cache(maxsize=256)
def _compile(pattern: str) -> re.Pattern[str]:
    out = []
    for part in re.split(r"(\*\*/|\*\*|\*|\?)", pattern):
        out.append(
            {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*", "?": "[^/]"}.get(part, re.escape(part))
        )
    return re.compile("".join(out), re.S)


def path_matches(path: str, pattern: str) -> bool:
    return _compile(pattern).fullmatch(path) is not None
