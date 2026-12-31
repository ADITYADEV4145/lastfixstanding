"""Mocked: these talk to FakeSprites, not to Fly.io, and cannot satisfy the live gate."""

# ruff: noqa: ASYNC110, ASYNC240, S603, S607
from __future__ import annotations

import asyncio
import base64
import json
import os
from pathlib import Path
from typing import Any

import httpx
import pytest
from lastfix.contracts.interfaces import (
    CapacityExceeded,
    LifecycleError,
    LifecycleProvider,
    OwnershipViolation,
    SandboxNotFound,
)
from lastfix.contracts.models import SandboxRef
from lastfix.lifecycle import SpritesApi, SpritesApiConfig, SpritesLifecycle, run_policy
from lastfix.lifecycle.errors import AccessDenied, InvalidPath, ProviderBusy, StreamInterrupted
from lastfix.lifecycle.sprites import KEEPER

from tests.unit.test_lifecycle_support import FakeSprites, ndjson, refusal, running

EXP = "exp_00aa"
NAME = "lfx-tmpl-exp-00aa"
FORK = "lfx-cand-exp-00aa-a"


@pytest.fixture
def fake(tmp_path: Path) -> FakeSprites:
    return FakeSprites(tmp_path)


async def template(life: SpritesLifecycle) -> SandboxRef:
    ref = await life.create(name="template", experiment_id=EXP, labels=[])
    await life.put_file(ref, "sentinel.txt", b"original")
    return ref


def sent(fake: FakeSprites, method: str, ending: str) -> list[Any]:
    return [b for m, p, b in fake.requests if m == method and p.endswith(ending)]


async def test_create_checkpoint_and_two_forks(fake: FakeSprites) -> None:
    life = fake.lifecycle()
    assert isinstance(life, LifecycleProvider)
    source = await template(life)
    assert source.name == NAME and source.sandbox_id == "sprite-1"
    assert sent(fake, "POST", "/sprites") == [{"name": NAME}]
    assert fake.sprites[NAME]["services"]["lastdrop"]["endpoint"] == {
        "port": 8000,
        "protocol": "http",
    }

    saved = await life.checkpoint(source, "clean")
    forks = [
        await life.fork(source, saved, name=n, role="candidate", labels=[]) for n in ("a", "b")
    ]
    assert sent(fake, "POST", "/fork")[0] == {
        "id": saved.checkpoint_id,
        "new_sprite_name": FORK,
        "ephemeral_disk": False,
    }
    for fork in forks:
        await life.put_file(fork, "sentinel.txt", fork.name.encode())
    assert [await life.get_file(f, "sentinel.txt") for f in forks] == [
        f.name.encode() for f in forks
    ]
    assert await life.get_file(source, "sentinel.txt") == b"original"
    assert {r.name for r in await life.list_owned(EXP)} == {source.name, *(f.name for f in forks)}


async def test_exec_passes_an_argument_list_and_decodes_base64(fake: FakeSprites) -> None:
    life = fake.lifecycle()
    ref = await template(life)
    done = await life.exec(ref, ["sh", "-c", "printf '\\377\\000'; echo no >&2; exit 7"])
    assert (done.exit_code, done.stdout, done.stderr) == (7, b"\xff\x00", b"no\n")
    body = sent(fake, "POST", "/exec")[-1]
    assert body["argv"][2:6] == ["timeout", "-k", "5", "60s"]
    assert "command" not in body and body["output_encoding"] == "base64"
    big = os.urandom(900_000)
    assert (await life.exec(ref, ["cat"], stdin=big)).stdout == big
    assert not [p for p in fake.home(ref.name).iterdir() if p.name.startswith(".lastfix-")]


async def test_a_timeout_leaves_nothing_running(fake: FakeSprites) -> None:
    life = fake.lifecycle()
    ref = await template(life)
    argv = ["sh", "-c", "setsid sleep 87.1001 >/dev/null 2>&1 & sleep 87.1001"]
    done = await life.exec(ref, argv, timeout_s=0.5)
    assert done.timed_out and done.exit_code == 124
    assert running("87.1001") == []


async def test_the_api_reporting_its_own_timeout_counts_as_one(fake: FakeSprites) -> None:
    life = fake.lifecycle()
    ref = await template(life)
    error = {"code": "exec_timeout", "message": "killed", "details": {}, "request_id": None}
    fake.plan("POST", r".*/exec", ndjson({"type": "error", "error": error}))
    assert (await life.exec(ref, ["sleep", "1"])).timed_out


async def test_cancelling_kills_the_remote_command(fake: FakeSprites) -> None:
    life = fake.lifecycle()
    ref = await template(life)
    argv = ["sh", "-c", "setsid sleep 87.2002 & sleep 87.2002"]
    task = asyncio.create_task(life.exec(ref, argv))
    while len(running("87.2002")) < 2:
        await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert running("87.2002") == []
    assert not sent(fake, "POST", "/stop")


async def test_cancelling_stops_the_sprite_when_the_kill_cannot_be_confirmed(
    fake: FakeSprites,
) -> None:
    life = fake.lifecycle()
    ref = await template(life)
    task = asyncio.create_task(life.exec(ref, ["sleep", "87.3003"]))
    while not running("87.3003"):
        await asyncio.sleep(0.01)
    fake.plan("GET", r".*/exec", refusal(403, "forbidden"))
    fake.plan("POST", r".*/exec", refusal(403, "forbidden"))
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert sent(fake, "POST", "/stop") == [{"cold": True, "force": True}]
    assert running("87.3003") == []


@pytest.mark.parametrize("path", ["../x", "/etc/passwd", "a/../../../x", "x\0y"])
async def test_paths_outside_the_home_never_reach_the_api(fake: FakeSprites, path: str) -> None:
    life = fake.lifecycle()
    ref = await template(life)
    before = len(fake.requests)
    for call in (life.put_file(ref, path, b"x"), life.get_file(ref, path)):
        with pytest.raises(InvalidPath):
            await call
    with pytest.raises(InvalidPath):
        await life.exec(ref, ["true"], cwd=path)
    assert len(fake.requests) == before


async def test_links_in_the_sandbox_are_refused(fake: FakeSprites, tmp_path: Path) -> None:
    life = fake.lifecycle()
    ref = await template(life)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret").write_text("secret")
    repo = fake.home(ref.name) / "repo"
    os.symlink(outside, repo / "folder")
    os.symlink(outside / "secret", repo / "file")
    for path in ("folder/secret", "file", "missing"):
        with pytest.raises(InvalidPath):
            await life.get_file(ref, path)
    with pytest.raises(InvalidPath):
        await life.put_file(ref, "folder/new", b"x")
    await life.put_file(ref, "file", b"replaces the link itself")
    assert [p.name for p in outside.iterdir()] == ["secret"]
    assert (outside / "secret").read_text() == "secret"
    with pytest.raises(InvalidPath, match="too large"):
        await life.get_file(ref, "sentinel.txt", max_bytes=2)


async def test_an_error_inside_a_200_is_an_error(fake: FakeSprites) -> None:
    life = fake.lifecycle()
    source = await template(life)
    saved = await life.checkpoint(source, "clean")
    error = {"code": "invalid_config", "message": "no", "details": {}, "request_id": "r"}
    fake.plan(
        "POST",
        r".*/fork",
        ndjson({"type": "sprite_status", "status": "booting"}, {"type": "error", "error": error}),
    )
    with pytest.raises(LifecycleError, match="invalid_config") as caught:
        await life.fork(source, saved, name="a", role="candidate", labels=[])
    assert caught.value.code == "invalid_config"
    assert [r.name for r in await life.list_owned(EXP)] == [NAME]

    flat = {"type": "error", "code": "checkpoint_already_exists", "error": "in use"}
    fake.plan("POST", r".*/checkpoint", ndjson(flat))
    with pytest.raises(LifecycleError, match="checkpoint_already_exists"):
        await life.checkpoint(source, "again")


@pytest.mark.parametrize(
    ("status", "code"),
    [(402, "free_plan_limit"), (429, "org_limit_exceeded"), (403, "sprite_spend_limit_reached")],
)
async def test_plan_limits_are_capacity_and_free_the_name(
    fake: FakeSprites, status: int, code: str
) -> None:
    life = fake.lifecycle()
    source = await template(life)
    saved = await life.checkpoint(source, "clean")
    fake.plan("POST", r".*/fork", refusal(status, code))
    with pytest.raises(CapacityExceeded):
        await life.fork(source, saved, name="a", role="candidate", labels=[])
    assert len(sent(fake, "POST", "/fork")) == 1
    assert (await life.fork(source, saved, name="a", role="candidate", labels=[])).name == FORK


async def test_a_problem_document_without_a_code_still_means_capacity(fake: FakeSprites) -> None:
    fake.plan("POST", "/sprites", httpx.Response(402, json={"title": "Payment required"}))
    with pytest.raises(CapacityExceeded):
        await fake.lifecycle().create(name="template", experiment_id=EXP, labels=[])


async def test_rate_limits_are_waited_out_and_then_reported(fake: FakeSprites) -> None:
    life = fake.lifecycle()
    fake.plan("POST", "/sprites", refusal(429, "rate_limited", **{"retry-after": "0"}))
    ref = await life.create(name="template", experiment_id=EXP, labels=[])
    assert len(sent(fake, "POST", "/sprites")) == 2
    for _ in range(4):
        fake.plan("POST", r".*/exec", refusal(429, "rate_limited", **{"retry-after": "7"}))
    with pytest.raises(ProviderBusy) as caught:
        await life.exec(ref, ["true"])
    assert caught.value.retry_after_s == 7 and caught.value.retryable


async def test_a_server_error_does_not_run_a_command_twice(fake: FakeSprites) -> None:
    life = fake.lifecycle()
    ref = await template(life)
    before = len(sent(fake, "POST", "/exec"))
    fake.plan("POST", r".*/exec", httpx.Response(502, text="bad gateway"))
    with pytest.raises(ProviderBusy):
        await life.exec(ref, ["touch", "ran"])
    commands = [b["argv"] for b in sent(fake, "POST", "/exec")[before:]]
    assert sum("touch" in argv for argv in commands) == 1


class Cut(httpx.AsyncByteStream):
    async def __aiter__(self) -> Any:
        yield b'{"type":"sprite_status","status":"booting"}\n'
        raise httpx.ReadError("connection reset")


@pytest.mark.parametrize(
    "answer",
    [
        lambda: httpx.Response(200, stream=Cut()),
        lambda: ndjson({"type": "sprite_status", "status": "booting"}),
        lambda: httpx.Response(200, text='{"type":"fork","spri'),
    ],
)
async def test_an_interrupted_fork_is_never_called_a_success(
    fake: FakeSprites, answer: Any
) -> None:
    life = fake.lifecycle()
    source = await template(life)
    saved = await life.checkpoint(source, "clean")
    fake.plan("POST", r".*/fork", answer())
    with pytest.raises(StreamInterrupted):
        await life.fork(source, saved, name="a", role="candidate", labels=[])


async def test_an_interrupted_fork_that_did_happen_is_adopted(fake: FakeSprites) -> None:
    life = fake.lifecycle()
    source = await template(life)
    saved = await life.checkpoint(source, "clean")

    def forked_then_lost(_: httpx.Request) -> httpx.Response:
        fake.add(FORK, ["lastfix-sandbox"], fake.home(NAME))
        return httpx.Response(200, stream=Cut())

    fake.plan("POST", r".*/fork", forked_then_lost)
    ref = await life.fork(source, saved, name="a", role="candidate", labels=[])
    assert ref.sandbox_id == fake.sprites[FORK]["id"]
    await life.destroy(ref)
    assert FORK not in fake.sprites


async def test_cancelling_a_fork_removes_what_it_made(fake: FakeSprites) -> None:
    life = fake.lifecycle()
    source = await template(life)
    saved = await life.checkpoint(source, "clean")

    def forked_and_cancelled(_: httpx.Request) -> httpx.Response:
        fake.add(FORK, [], fake.home(NAME))
        task.cancel()
        return httpx.Response(200, stream=Slow())

    class Slow(httpx.AsyncByteStream):
        async def __aiter__(self) -> Any:
            await asyncio.sleep(5)
            yield b""

    fake.plan("POST", r".*/fork", forked_and_cancelled)
    task = asyncio.create_task(life.fork(source, saved, name="a", role="candidate", labels=[]))
    with pytest.raises(asyncio.CancelledError):
        await task
    assert list(fake.sprites) == [NAME]


async def test_a_lost_command_is_killed_and_reported_as_unknown(fake: FakeSprites) -> None:
    life = fake.lifecycle()
    ref = await template(life)
    fake.plan("POST", r".*/exec", ndjson({"type": "exec_status", "status": "accepted"}))
    with pytest.raises(StreamInterrupted):
        await life.exec(ref, ["true"])
    assert "LASTFIX_RUN=" in sent(fake, "POST", "/exec")[-1]["argv"][-1]


async def test_destroy_only_touches_recorded_sprites(fake: FakeSprites) -> None:
    life = fake.lifecycle()
    ref = await template(life)
    fake.add("lastfix-hub", ["lastfix-controller"])
    fake.add("somebody-else", [])
    fake.add(FORK, ["lastfix-sandbox"])
    for name in ("lastfix-hub", "somebody-else", FORK):
        strange = ref.model_copy(update={"name": name, "sandbox_id": fake.sprites[name]["id"]})
        with pytest.raises(OwnershipViolation):
            await life.destroy(strange)
    assert await life.unrecorded(EXP) == [FORK]

    fake.sprites[NAME]["id"] = "sprite-replaced"
    with pytest.raises(OwnershipViolation):
        await life.destroy(ref)
    assert not sent(fake, "DELETE", NAME)
    fake.sprites[NAME]["id"] = ref.sandbox_id
    await life.destroy(ref)
    await life.destroy(ref)
    assert set(fake.sprites) == {"lastfix-hub", "somebody-else", FORK}
    assert not await life.exists(ref)


async def test_a_sandbox_never_gets_the_controllers_label(fake: FakeSprites) -> None:
    life = fake.lifecycle()
    with pytest.raises(OwnershipViolation):
        await life.create(name="template", experiment_id=EXP, labels=["lastfix-controller"])
    source = await template(life)
    saved = await life.checkpoint(source, "clean")
    fake.sprites[NAME]["labels"].append("lastfix-controller")
    with pytest.raises(OwnershipViolation, match="inherited"):
        await life.fork(source, saved, name="a", role="candidate", labels=[])
    assert FORK not in fake.sprites


async def test_only_a_candidate_keeps_the_way_to_its_model(fake: FakeSprites) -> None:
    life = fake.lifecycle()
    source = await template(life)
    open_to_model = run_policy(["model.example"])
    await life.set_network_policy(source, open_to_model)
    saved = await life.checkpoint(source, "clean")
    rules = {}
    for role in ("candidate", "control", "evaluation"):
        fork = await life.fork(source, saved, name="1", role=role, labels=[])
        rules[role] = fake.sprites[fork.name]["policy"]
    closed = [{"domain": "*", "action": "deny"}]
    assert rules == {"candidate": open_to_model, "control": closed, "evaluation": closed}

    fake.plan("POST", r".*/policy/network", refusal(403, "forbidden"))
    with pytest.raises(AccessDenied):
        await life.fork(source, saved, name="2", role="evaluation", labels=[])
    assert "lfx-eval-exp-00aa-2" not in fake.sprites


async def test_fork_labels_are_the_real_ones_unless_relabelling_is_on(fake: FakeSprites) -> None:
    life = fake.lifecycle()
    source = await template(life)
    saved = await life.checkpoint(source, "clean")
    plain = await life.fork(source, saved, name="a", role="candidate", labels=["wanted"])
    assert "wanted" not in plain.labels

    admin = fake.lifecycle(relabel_forks=True)
    changed = await admin.fork(source, saved, name="b", role="candidate", labels=["wanted"])
    assert "wanted" in changed.labels
    assert "wanted" in fake.sprites[changed.name]["labels"]


async def test_access_and_missing_errors_are_typed(fake: FakeSprites) -> None:
    life = fake.lifecycle()
    ref = await template(life)
    fake.plan("POST", r".*/exec", refusal(403, "sprite_action_not_allowed"))
    with pytest.raises(AccessDenied):
        await life.exec(ref, ["true"])
    del fake.sprites[NAME]
    with pytest.raises(SandboxNotFound):
        await life.exec(ref, ["true"])
    assert await life.list_owned(EXP) == []


async def test_limits_of_the_exec_call_are_checked_before_sending(fake: FakeSprites) -> None:
    life = fake.lifecycle()
    ref = await template(life)
    with pytest.raises(LifecycleError, match="585 s"):
        await life.exec(ref, ["true"], timeout_s=900)
    with pytest.raises(LifecycleError, match="longer than"):
        await life.exec(ref, ["echo", "x" * 9000])
    with pytest.raises(LifecycleError, match="empty policy"):
        await life.set_network_policy(ref, [])


def test_the_token_is_neither_printed_nor_sent_in_clear() -> None:
    config = SpritesApiConfig(token="very-secret")
    assert "very-secret" not in repr(config)
    with pytest.raises(ValueError, match="https"):
        SpritesApiConfig(base_url="http://sprite.internal/v1", token="very-secret")
    assert SpritesApiConfig(base_url="http://sprite.internal/v1").token is None


async def test_without_a_token_no_authorization_header_is_sent(tmp_path: Path) -> None:
    from lastfix.lifecycle import SpritesApi

    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        body = {"type": "exec", "exit_status": 0, "stdout": base64.b64encode(b"x").decode()}
        return httpx.Response(200, text=json.dumps(body))

    http = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    api = SpritesApi(SpritesApiConfig(base_url="http://sprite.internal/v1"), http)
    assert (await api.exec("s", ["true"])).stdout == b"x"
    assert "authorization" not in seen[0].headers
    assert str(seen[0].url) == "http://sprite.internal/v1/sprites/s/exec"


HTML = httpx.Response(200, text="<html>Just a moment</html>")


@pytest.mark.parametrize("body", [HTML, httpx.Response(200, json={"sprites": "none"})])
async def test_an_answer_of_another_shape_is_a_lifecycle_error(
    tmp_path: Path, body: httpx.Response
) -> None:
    calls = 0

    async def answer(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, content=body.content, headers=body.headers)

    config = SpritesApiConfig(base_url="http://127.0.0.1:1", max_retry_wait_s=0)
    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as http:
        api = SpritesApi(config, http)
        with pytest.raises(StreamInterrupted):
            await api.list_sprites("lfx-")
        assert calls == (config.attempts if body is HTML else 1)
        if body is HTML:
            calls = 0
            with pytest.raises(StreamInterrupted):
                await api.create_sprite({"name": "lfx-x"})
            assert calls == 1


async def test_what_left_the_shops_environment_ends_with_it(
    fake: FakeSprites, tmp_path: Path
) -> None:
    life = fake.lifecycle()
    ref = await template(life)
    seen = tmp_path / "pid"
    hide = (
        "import os, time\n"
        "if os.fork() == 0:\n"
        "    os.setsid()\n"
        "    if os.fork() == 0:\n"
        f"        open({str(seen)!r}, 'w').write(str(os.getpid()))\n"
        "        os.execve('/bin/sleep', ['sleep', '60'], {})\n"
        "    os._exit(0)\n"
        "time.sleep(60)\n"
    )
    argv = ["python3", "-I", "-c", KEEPER, "run", f"{ref.workdir}/log", "", "python3", "-c", hide]
    task = asyncio.create_task(life.exec(ref, argv, env={"LASTFIX_APP": "a" * 24}))
    while not seen.exists() or not seen.read_text():
        await asyncio.sleep(0.02)
    pid = int(seen.read_text())
    assert await life.end_family(ref, f"LASTFIX_APP={'a' * 24}", "python3")
    await task
    assert pid not in running("60")


async def test_an_empty_argument_arrives(fake: FakeSprites) -> None:
    life = fake.lifecycle()
    ref = await template(life)
    words = ["", "two words", "", '$HOME `x` "q"', *map(str, range(12)), ""]
    done = await life.exec(ref, ["printf", "[%s]", *words])
    assert done.stdout.decode() == "".join(f"[{w}]" for w in words)


async def test_a_sandbox_without_its_services_is_removed(fake: FakeSprites) -> None:
    fake.plan("PUT", rf"/sprites/{NAME}/services/lastdrop-2", refusal(403, "forbidden"))
    with pytest.raises(AccessDenied):
        await fake.lifecycle().create(name="template", experiment_id=EXP, labels=[])
    assert fake.sprites == {}


async def test_a_token_that_may_not_label_is_explained_and_files_have_a_type(
    tmp_path: Path,
) -> None:
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.method == "PUT":
            return httpx.Response(200, json={})
        return httpx.Response(403, json={"error": "this token cannot choose sprite labels"})

    http = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    api = SpritesApi(SpritesApiConfig(token="t", stream_timeout_s=99), http)
    with pytest.raises(AccessDenied, match="only a name"):
        await api.create_sprite({"name": "lfx-tmpl-x", "labels": ["mine"]})
    assert seen[0].extensions["timeout"]["read"] == 99
    await api.write_file("lfx-tmpl-x", "/tmp/x", b"x")  # noqa: S108
    assert seen[1].headers["content-type"] == "application/octet-stream"
    await api.close()
