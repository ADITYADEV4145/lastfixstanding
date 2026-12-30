from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import textwrap
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from forkcast.evaluation import keeper
from forkcast.leftovers import OWNER, PREFIX, new_marker, note, sweep_notes, sweep_scratch
from forkcast.lifecycle import LocalLifecycle

from tests.security import shop_variants as shop
from tests.unit.test_eval_support import ROOT


def alive(pid: int) -> bool:
    try:
        return Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[0] != "Z"
    except OSError:
        return False


def until(what: Callable[[], object], seconds: float = 20) -> object:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if found := what():
            return found
        time.sleep(0.02)
    pytest.fail("it did not happen in time")


def sleeper(env: dict[str, str]) -> subprocess.Popen[bytes]:
    return subprocess.Popen(["/bin/sleep", "60"], env=env)  # noqa: S603


def orphan_note(path: Path, marker: str, **changes: object) -> None:
    note(path, marker)
    owner = json.loads(path.read_text()) | {"started": "1"} | changes
    path.write_text(json.dumps(owner))


def test_only_marked_processes_of_a_dead_controller_are_ended(tmp_path: Path) -> None:
    ours, live = new_marker("FORKCAST_APP"), new_marker("FORKCAST_APP")
    foreign = "HOME=/nobody"
    processes = [sleeper(dict([marker.split("=")])) for marker in (ours, live, foreign, f"{ours}0")]
    folders = [tmp_path / f"{PREFIX}{n}" for n in range(3)]
    for folder in folders:
        folder.mkdir()
    orphan_note(folders[0] / OWNER, ours)
    note(folders[1] / OWNER, live)
    orphan_note(folders[2] / OWNER, foreign)
    try:
        assert sweep_scratch(tmp_path) == 1
        assert processes[0].wait(5) == -signal.SIGKILL
        assert all(alive(p.pid) for p in processes[1:])
        assert [f.exists() for f in folders] == [False, True, True]
    finally:
        for process in processes:
            process.kill()
            process.wait()


def test_a_command_of_a_killed_controller_ends_with_the_next_start(tmp_path: Path) -> None:
    LocalLifecycle(tmp_path)
    marker = new_marker("FORKCAST_RUN")
    process = sleeper(dict([marker.split("=")]))
    orphan_note(tmp_path / "running" / "x.json", marker)
    try:
        LocalLifecycle(tmp_path)
        assert process.wait(5) == -signal.SIGKILL
        assert sweep_notes(tmp_path / "running") == 0
    finally:
        process.kill()
        process.wait()


def test_the_keeper_ends_what_left_its_session_and_its_environment(tmp_path: Path) -> None:
    marker = new_marker("FORKCAST_APP")
    name, _, value = marker.partition("=")
    hide = "import os\nif os.fork() == 0:\n os.setsid()\n if os.fork() == 0:\n"
    hide += f"  open({str(tmp_path / 'pid')!r}, 'w').write(str(os.getpid()))\n"
    hide += (
        "  os.execve('/bin/sleep', ['sleep', '60'], {})\n os._exit(0)\nimport time\ntime.sleep(60)"
    )
    argv = [sys.executable, "-I", keeper.__file__, "run", str(tmp_path / "log"), ""]
    kept = subprocess.Popen(  # noqa: S603
        [*argv, sys.executable, "-c", hide], env={name: value}, stdin=subprocess.DEVNULL
    )
    pid = int(str(until(lambda: (tmp_path / "pid").exists() and (tmp_path / "pid").read_text())))
    until(lambda: Path(f"/proc/{pid}/cmdline").read_bytes().startswith(b"sleep"))
    assert keeper.end(marker)
    kept.wait(5)
    assert not alive(pid)


CONTROLLER = """
import asyncio, sys
from pathlib import Path
sys.path[:0] = [{root!r}, {backend!r}]
from tests.security.test_evaluator_attacks import judge
asyncio.run(judge(Path(sys.argv[1]), "flash-sale-two-workers", "steady-sale", "double-click"))
"""


def running_in(folder: Path) -> list[int]:
    found = []
    for entry in Path("/proc").glob("[0-9]*"):
        try:
            if os.readlink(entry / "cwd").startswith(str(folder)) and alive(int(entry.name)):
                found.append(int(entry.name))
        except OSError:
            continue
    return found


@pytest.mark.parametrize("keeper_too", [False, True])
def test_kill_nine_leaves_no_shop_behind(tmp_path: Path, keeper_too: bool) -> None:
    """The keeper sees that its controller is gone. If it is killed as well, the next start does."""
    workdir, scratch = shop.right_fix(tmp_path / "shop"), tmp_path / "scratch"
    scratch.mkdir()
    script = textwrap.dedent(CONTROLLER).format(root=str(ROOT), backend=str(ROOT / "backend"))
    controller = subprocess.Popen(  # noqa: S603
        [sys.executable, "-c", script, str(workdir)], env={**os.environ, "TMPDIR": str(scratch)}
    )
    try:
        until(lambda: len(running_in(workdir)) >= 3)
    finally:
        keepers = [
            pid
            for pid in running_in(workdir)
            if b"keeper.py" in Path(f"/proc/{pid}/cmdline").read_bytes()
        ]
        controller.kill()
        controller.wait()
    if keeper_too:
        for pid in keepers:
            os.kill(pid, signal.SIGKILL)
        sweep_scratch(scratch)
    until(lambda: not running_in(workdir), 10)
    until(lambda: not list(scratch.glob(f"{PREFIX}*")), 10)
