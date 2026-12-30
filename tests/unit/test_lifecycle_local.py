# ruff: noqa: ASYNC110, ASYNC240, S603, S607
from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path

import pytest
from forkcast.contracts.interfaces import (
    CapacityExceeded,
    LifecycleError,
    LifecycleProvider,
    OwnershipViolation,
    SandboxNotFound,
)
from forkcast.contracts.models import ExecutionMode, SandboxRef
from forkcast.lifecycle import LocalLifecycle
from forkcast.lifecycle.errors import InvalidPath
from forkcast.lifecycle.names import sandbox_name
from forkcast.lifecycle.treehash import tree_digest

from tests.unit.test_lifecycle_support import running

EXP = "exp_00aa"


@pytest.fixture
def life(tmp_path: Path) -> LocalLifecycle:
    return LocalLifecycle(tmp_path / "data")


async def template(life: LocalLifecycle) -> SandboxRef:
    ref = await life.create(name="template", experiment_id=EXP, labels=["forkcast-sandbox"])
    await life.put_file(ref, "sentinel.txt", b"original")
    return ref


async def test_it_is_a_provider_that_admits_to_being_local(life: LocalLifecycle) -> None:
    assert isinstance(life, LifecycleProvider)
    ref = await template(life)
    assert ref.mode is ExecutionMode.LOCAL
    assert ref.name == "forkcast-exp-00aa-template"
    assert (await life.checkpoint(ref, "x")).mode is ExecutionMode.LOCAL


async def test_forks_are_separate_and_leave_the_source_alone(life: LocalLifecycle) -> None:
    source = await template(life)
    before = tree_digest(source.workdir)
    saved = await life.checkpoint(source, "clean")
    a, b = await asyncio.gather(
        *(life.fork(source, saved, name=n, role="candidate", labels=[]) for n in ("a", "b"))
    )
    await life.put_file(a, "sentinel.txt", b"from a")
    await life.exec(b, ["sh", "-c", "echo from b > sentinel.txt; mkdir deep; echo x > deep/new"])

    assert await life.get_file(a, "sentinel.txt") == b"from a"
    assert await life.get_file(b, "sentinel.txt") == b"from b\n"
    assert await life.get_file(source, "sentinel.txt") == b"original"
    assert tree_digest(source.workdir) == before
    assert tree_digest(a.workdir) != tree_digest(b.workdir) != before

    late = await life.fork(source, saved, name="late", role="evaluation", labels=[])
    assert tree_digest(late.workdir) == before
    assert len({source.sandbox_id, a.sandbox_id, b.sandbox_id, late.sandbox_id}) == 4


async def test_a_fork_shows_the_checkpoint_and_not_later_changes(life: LocalLifecycle) -> None:
    source = await template(life)
    saved = await life.checkpoint(source, "clean")
    await life.put_file(source, "sentinel.txt", b"changed later")
    fork = await life.fork(source, saved, name="a", role="control", labels=[])
    assert await life.get_file(fork, "sentinel.txt") == b"original"


async def test_exec_reports_what_happened(life: LocalLifecycle) -> None:
    ref = await template(life)
    done = await life.exec(ref, ["sh", "-c", "cat; echo err >&2; exit 3"], stdin=b"in")
    assert (done.exit_code, done.stdout, done.stderr) == (3, b"in", b"err\n")
    assert (await life.exec(ref, ["no-such-program"])).exit_code == 127
    assert (await life.exec(ref, ["sh", "-c", "kill -9 $$"])).exit_code == 137
    spaced = await life.exec(ref, ["printf", "%s", "$HOME; rm -rf /"])
    assert spaced.stdout == b"$HOME; rm -rf /"


async def test_output_is_capped_without_stalling_the_command(life: LocalLifecycle) -> None:
    ref = await template(life)
    argv = ["sh", "-c", "head -c 3000000 /dev/zero; echo done > finished"]
    done = await life.exec(ref, argv, max_output_bytes=1000)
    assert done.truncated and len(done.stdout) == 1000 and done.exit_code == 0
    assert await life.get_file(ref, "finished") == b"done\n"


async def test_the_controllers_environment_stays_out(
    life: LocalLifecycle, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FORKCAST_SPRITES_TOKEN", "must-not-leak")
    ref = await template(life)
    seen = (await life.exec(ref, ["env"], env={"GIVEN": "yes"})).stdout.decode()
    names = {line.split("=")[0] for line in seen.splitlines()}
    assert "must-not-leak" not in seen
    assert names == {"PATH", "HOME", "TMPDIR", "LANG", "GIVEN", "FORKCAST_RUN"}


async def test_a_timeout_kills_children_even_in_their_own_session(life: LocalLifecycle) -> None:
    ref = await template(life)
    started = time.monotonic()
    argv = ["sh", "-c", "setsid sleep 86.1001 & sleep 86.1001 & sleep 86.1001"]
    done = await life.exec(ref, argv, timeout_s=0.5)
    assert done.timed_out and done.exit_code == 124
    assert time.monotonic() - started < 5
    assert running("86.1001") == []


async def test_cancelling_the_caller_kills_the_command(life: LocalLifecycle) -> None:
    ref = await template(life)
    argv = ["sh", "-c", "setsid sleep 86.2002 & touch started; sleep 86.2002"]
    task = asyncio.create_task(life.exec(ref, argv))
    while not Path(ref.workdir, "started").exists():
        await asyncio.sleep(0.01)
    assert running("86.2002")
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert running("86.2002") == []


async def test_background_children_do_not_outlive_or_block_exec(life: LocalLifecycle) -> None:
    ref = await template(life)
    started = time.monotonic()
    done = await life.exec(ref, ["sh", "-c", "sleep 86.3003 & echo hi"], timeout_s=20)
    assert done.stdout == b"hi\n" and not done.timed_out
    assert time.monotonic() - started < 5
    assert running("86.3003") == []


@pytest.mark.parametrize(
    "path", ["../x", "a/../../x", "/etc/passwd", "a/../../../../etc/passwd", "x\0y", "/"]
)
async def test_paths_outside_the_sandbox_are_refused(life: LocalLifecycle, path: str) -> None:
    ref = await template(life)
    with pytest.raises(InvalidPath):
        await life.put_file(ref, path, b"x")
    with pytest.raises(InvalidPath):
        await life.get_file(ref, path)
    if path != "/":
        with pytest.raises(InvalidPath):
            await life.exec(ref, ["true"], cwd=path)


async def test_links_are_never_followed(life: LocalLifecycle, tmp_path: Path) -> None:
    ref = await template(life)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret").write_text("secret")
    os.symlink(outside, Path(ref.workdir, "folder"))
    os.symlink(outside / "secret", Path(ref.workdir, "file"))
    os.mkfifo(Path(ref.workdir, "pipe"))
    for path in ("folder/secret", "file", "pipe", "missing"):
        with pytest.raises(InvalidPath):
            await life.get_file(ref, path)
    with pytest.raises(InvalidPath):
        await life.put_file(ref, "folder/new", b"x")
    with pytest.raises(InvalidPath):
        await life.exec(ref, ["true"], cwd="folder")
    await life.put_file(ref, "file", b"replaces the link itself")
    assert (outside / "secret").read_text() == "secret"
    assert [p.name for p in outside.iterdir()] == ["secret"]


async def test_files_keep_mode_and_size_limits(life: LocalLifecycle) -> None:
    ref = await template(life)
    await life.put_file(ref, "bin/run", b"#!/bin/sh\necho ok\n", mode=0o755)
    assert (await life.exec(ref, ["./bin/run"])).stdout == b"ok\n"
    with pytest.raises(InvalidPath, match="larger"):
        await life.get_file(ref, "bin/run", max_bytes=3)


async def test_destroy_is_scoped_and_can_be_repeated(life: LocalLifecycle, tmp_path: Path) -> None:
    mine = await template(life)
    other = await life.create(name="template", experiment_id="exp_other", labels=[])
    foreign = [
        mine.model_copy(update={"experiment_id": "exp_other"}),
        mine.model_copy(update={"name": "forkcast-hub"}),
        mine.model_copy(update={"name": "somebody-else"}),
        mine.model_copy(update={"name": "forkcast-exp-00aa-unknown"}),
        mine.model_copy(update={"sandbox_id": "lsb_other"}),
    ]
    for ref in foreign:
        with pytest.raises(OwnershipViolation):
            await life.destroy(ref)
    await life.destroy(mine)
    await life.destroy(mine)
    assert not await life.exists(mine)
    assert await life.exists(other)
    assert await life.list_owned(EXP) == []
    assert [r.name for r in await life.list_owned("exp_other")] == [other.name]
    with pytest.raises(SandboxNotFound):
        await life.exec(mine, ["true"])


async def test_ownership_survives_a_restart(life: LocalLifecycle, tmp_path: Path) -> None:
    ref = await template(life)
    again = LocalLifecycle(tmp_path / "data")
    assert await again.list_owned(EXP) == [ref]
    await again.destroy(ref)
    assert not Path(ref.workdir).exists()


async def test_the_sandbox_limit_is_enforced(tmp_path: Path) -> None:
    life = LocalLifecycle(tmp_path, max_sandboxes=2)
    source = await template(life)
    saved = await life.checkpoint(source, "clean")
    first = await life.fork(source, saved, name="a", role="control", labels=[])
    with pytest.raises(CapacityExceeded):
        await life.fork(source, saved, name="b", role="candidate", labels=[])
    await life.destroy(first)
    await life.fork(source, saved, name="b", role="candidate", labels=[])


async def test_a_fork_needs_its_own_sources_checkpoint(life: LocalLifecycle) -> None:
    source = await template(life)
    saved = await life.checkpoint(source, "clean")
    other = await life.create(name="template", experiment_id="exp_other", labels=[])
    with pytest.raises(OwnershipViolation):
        await life.fork(other, saved, name="a", role="control", labels=[])
    with pytest.raises(SandboxNotFound):
        await life.fork(
            source,
            saved.model_copy(update={"checkpoint_id": "../sandboxes"}),
            name="a",
            role="control",
            labels=[],
        )


def test_the_digest_can_be_repeated_with_coreutils(tmp_path: Path) -> None:
    import subprocess

    (tmp_path / "app").mkdir()
    (tmp_path / "app/b.py").write_text("b")
    (tmp_path / "a.txt").write_text("a")
    expected = tree_digest(str(tmp_path))
    for ignored in (".venv/x", "app/__pycache__/b.pyc", ".git/HEAD", "shop.db", "shop.db-wal"):
        path = tmp_path / ignored
        path.parent.mkdir(exist_ok=True)
        path.write_text("ignored")
    script = "find . -type f -name '*.py' -o -name '*.txt' | LC_ALL=C sort | xargs sha256sum"
    shell = subprocess.run(
        ["sh", "-c", f"({script}) | sha256sum"], cwd=tmp_path, capture_output=True, check=True
    )
    assert tree_digest(str(tmp_path)) == expected == shell.stdout.split()[0].decode()
    os.symlink("a.txt", tmp_path / "link")
    with pytest.raises(OSError, match="symbolic link"):
        tree_digest(str(tmp_path))


def test_names_stay_inside_the_experiment() -> None:
    given = "forkcast-exp-00aa-cand-1f2e3d"
    assert sandbox_name(given, EXP) == given
    assert sandbox_name("Cand A", EXP) == "forkcast-exp-00aa-cand-a"
    assert sandbox_name("forkcast-hub", EXP) == "forkcast-exp-00aa-hub"
    assert "--" not in sandbox_name("a--b__c", EXP)
    with pytest.raises(LifecycleError):
        sandbox_name("x" * 60, EXP)
