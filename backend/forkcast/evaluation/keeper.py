"""Starts one program and can end everything that came out of it. Standard library only.

As a script it keeps the program: whatever the program starts, in whatever session and with
whatever environment, stays below this process and ends with it. The same text runs in a Sprite.

    keeper.py run LOG FOLDER PROGRAM...   FOLDER is removed when the parent is gone, "" for none
    keeper.py end NAME=VALUE              ends every process with this in its environment
"""

import ctypes
import os
import select
import shutil
import signal
import subprocess
import sys
import time

_CHILD_SUBREAPER = 36
_TICK_S = 0.05


def _parents() -> dict[int, int]:
    """The parent of every process that is still running. Zombies are left out."""
    found = {}
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            with open(f"/proc/{pid}/stat", "rb") as stat:
                state, parent = stat.read().rpartition(b")")[2].split()[:2]
        except OSError:
            continue
        if state not in (b"Z", b"X"):
            found[int(pid)] = int(parent)
    return found


def _below(tops: set[int], parents: dict[int, int]) -> set[int]:
    found, fresh = set(tops), set(tops)
    while fresh:
        fresh = {pid for pid, parent in parents.items() if parent in fresh} - found
        found |= fresh
    return found


def _marked(marker: str, pids: dict[int, int]) -> set[int]:
    found = set()
    for pid in pids:
        try:
            with open(f"/proc/{pid}/environ", "rb") as env:
                if marker.encode() in env.read().split(b"\0"):
                    found.add(pid)
        except OSError:
            continue
    return found


def _kill(pids: set[int]) -> None:
    for pid in sorted(pids):
        try:
            os.kill(pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            continue


def end(marker: str, limit_s: float = 5.0) -> bool:
    """SIGKILL for every process that carries the marker and for all their descendants.

    Orphans move up to the topmost process, so that one goes last. True once nothing is left.
    """
    deadline = time.monotonic() + limit_s
    while True:
        parents = _parents()
        parents.pop(os.getpid(), None)
        found = _below(_marked(marker, parents), parents)
        if not found:
            return True
        if time.monotonic() > deadline:
            return False
        tops = {pid for pid in found if parents[pid] not in found}
        _kill(found - tops or tops)
        time.sleep(0.005)


def _end_my_own() -> None:
    me = os.getpid()
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        while _reap() is not None:
            pass
        rest = _below({me}, _parents()) - {me}
        if not rest:
            return
        _kill(rest)
        time.sleep(0.005)


def _reap() -> tuple[int, int] | None:
    try:
        pid, status = os.waitpid(-1, os.WNOHANG)
    except ChildProcessError:
        return None
    return (pid, os.waitstatus_to_exitcode(status)) if pid else None


def run(log: str, folder: str, argv: list[str]) -> int:
    """Ends when the program does. With a folder it also ends when standard input closes."""
    try:
        ctypes.CDLL(None).prctl(_CHILD_SUBREAPER, 1, 0, 0, 0)
    except (OSError, AttributeError):
        pass
    with open(log, "wb") as out:
        child = subprocess.Popen(  # noqa: S603
            argv,
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    code = None
    while code is None:
        if not folder:
            time.sleep(_TICK_S)
        elif select.select([0], [], [], _TICK_S)[0] and not os.read(0, 1):
            break
        while ended := _reap():
            if ended[0] == child.pid:
                code = child.returncode = ended[1]
    _end_my_own()
    if code is None and folder:
        shutil.rmtree(folder, ignore_errors=True)
        return 1
    return 128 - code if code is not None and code < 0 else code or 0


if __name__ == "__main__":
    if sys.argv[1] == "end":
        sys.exit(0 if end(sys.argv[2]) else 1)
    sys.exit(run(sys.argv[2], sys.argv[3], sys.argv[4:]))
