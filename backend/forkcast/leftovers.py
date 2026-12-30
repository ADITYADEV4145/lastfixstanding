"""Finds what a killed controller left behind, and nothing else.

Every program we start carries a random marker in its environment. While it may run, a small file
says which controller started it. A later controller ends what belongs to one that is gone.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import secrets
import shutil
import tempfile
from collections.abc import Iterator
from pathlib import Path

from .evaluation.keeper import end

PREFIX = "forkcast-run-"
OWNER = "owner.json"
_MARKER = re.compile(r"FORKCAST_(?:APP|RUN)=[0-9a-f]{24}")


def new_marker(name: str) -> str:
    return f"{name}={secrets.token_hex(12)}"


def _started(pid: int) -> str | None:
    """When a process began, so a later one with the same number is not taken for it."""
    try:
        return Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[19]
    except (OSError, IndexError):
        return None


def note(path: Path, marker: str) -> None:
    owner = {"pid": os.getpid(), "started": _started(os.getpid()), "marker": marker}
    path.write_text(json.dumps(owner))


@contextlib.contextmanager
def scratch(marker: str) -> Iterator[Path]:
    """A temporary folder that a later controller recognises and removes if this one dies."""
    folder = new_scratch(marker)
    try:
        yield folder
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def new_scratch(marker: str) -> Path:
    folder = Path(tempfile.mkdtemp(prefix=PREFIX))
    note(folder / OWNER, marker)
    return folder


def _orphaned(path: Path) -> str | None:
    """The marker in the note, if it is one of ours and its controller is gone."""
    try:
        if path.is_symlink() or path.stat().st_uid != os.getuid():
            return None
        owner = json.loads(path.read_bytes()[:1_000])
        pid, started, marker = owner["pid"], owner["started"], owner["marker"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not isinstance(pid, int) or not _MARKER.fullmatch(str(marker)):
        return None
    now = _started(pid)
    return None if now is not None and now == started else str(marker)


def sweep_scratch(parent: Path | None = None) -> int:
    """Ends the programs of dead controllers and removes their temporary folders."""
    found = 0
    for folder in (parent or Path(tempfile.gettempdir())).glob(f"{PREFIX}*"):
        if marker := _orphaned(folder / OWNER):
            end(marker)
            shutil.rmtree(folder, ignore_errors=True)
            found += 1
    return found


def sweep_notes(folder: Path) -> int:
    """The same for a folder that holds one note for each running command."""
    found = 0
    for path in folder.glob("*.json"):
        if marker := _orphaned(path):
            end(marker)
            path.unlink(missing_ok=True)
            found += 1
    return found
