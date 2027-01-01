"""Mocked: checks the scripts' decisions against FakeSprites. Nothing here reaches Fly.io."""

# ruff: noqa: S603, S607

from __future__ import annotations

import asyncio
import os
import shlex
import shutil
import signal
import subprocess
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from lastfix.compose import passphrase

from infrastructure import sprites_admin
from infrastructure.smoke import Smoke
from tests.unit.test_lifecycle_support import FakeSprites

HUB = sprites_admin.HUB


@pytest.fixture
def fake(tmp_path: Path) -> FakeSprites:
    return FakeSprites(tmp_path)


@pytest.mark.parametrize(("others", "together"), [(0, True), (1, False)])
async def test_the_smoke_script_runs_within_three_sprites(
    fake: FakeSprites,
    others: int,
    together: bool,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The fake cannot close a network, so this machine's curl stands in for a closed one.
    curl = tmp_path / "closed" / "curl"
    curl.parent.mkdir()
    real = shutil.which("curl")
    curl.write_text(f'#!/bin/sh\ncase "$*" in *https://*) exit 6 ;; esac\nexec {real} "$@"\n')
    curl.chmod(0o755)
    monkeypatch.setenv("PATH", f"{curl.parent}:{os.environ['PATH']}")
    for i in range(others):
        fake.add(f"somebody-{i}", [])
    receipt = await Smoke(fake.lifecycle(), patience_s=0.5).run()
    assert receipt["passed"], receipt["checks"]
    assert receipt["forks_side_by_side"] is together
    assert len({s["id"] for s in receipt["sprites"]}) == 3
    assert receipt["left_behind"] == []
    assert list(fake.sprites) == [f"somebody-{i}" for i in range(others)]


async def test_the_smoke_script_cleans_up_after_a_failure(fake: FakeSprites) -> None:
    life = fake.lifecycle()

    async def broken(*_: object) -> bytes:
        raise RuntimeError("went wrong")

    life.get_file = broken  # type: ignore[assignment, method-assign]
    with pytest.raises(RuntimeError, match="went wrong"):
        await Smoke(life, patience_s=0.5).run()
    assert fake.sprites == {}


INSTALL, SECRET = sprites_admin._install, sprites_admin._secret
END_SERVER = sprites_admin.END_SERVER
PHRASE = "a long enough phrase"
FREE = sprites_admin.chosen_settings("openrouter-free", None, "acme/shop")


@pytest.fixture
def hub(fake: FakeSprites, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The hub's folders and upload places inside the fake, and a small web build."""
    home = fake.home(HUB)
    uploads = {"/tmp/lastfix": f"{home}/upload"}  # noqa: S108
    fake.aliases = {"/home/sprite/": f"{home}/", **uploads}
    pages = tmp_path / "web" / "out"
    pages.mkdir(parents=True)
    (pages / "index.html").write_text("<p>pages</p>")
    monkeypatch.setattr(sprites_admin, "WEB", tmp_path / "web")

    async def install(api: object, commit: str) -> None:
        (home / "lastfix").mkdir(exist_ok=True)

    async def answers(api: object) -> None:
        return None

    def as_we_are(path: str, text: str) -> None:
        # There is no user called sprite here, so the change of owner is left out.
        where = Path(fake.local(HUB, path))
        where.parent.mkdir(parents=True, exist_ok=True)
        where.write_text(text)

    async def secret(api: object, path: str, text: str) -> None:
        as_we_are(path, text)

    # The fake runs commands on this machine, where another server may be at work.
    monkeypatch.setattr(sprites_admin, "END_SERVER", ["true"])
    monkeypatch.setattr(sprites_admin, "_install", install)
    monkeypatch.setattr(sprites_admin, "_answers", answers)
    monkeypatch.setattr(sprites_admin, "_secret", secret)
    return home


async def admin_setup(fake: FakeSprites, *, yes: bool = True, **changes: Any) -> list[list[str]]:
    asked: list[list[str]] = []
    given = {"org": "acme", "chosen": FREE, "hub_token": "hub-token-value", **changes}

    def fly(args: Sequence[str]) -> str:
        asked.append(list(args))
        return ""

    await sprites_admin.setup(
        fake.lifecycle().api, sprites_admin.Plan(**given), yes=yes, fly=fly, ask=lambda: PHRASE
    )
    return asked


async def test_setup_only_explains_itself_without_yes(
    fake: FakeSprites, capsys: pytest.CaptureFixture[str]
) -> None:
    await admin_setup(fake, yes=False)
    assert fake.requests == []
    out = capsys.readouterr().out
    assert "Nothing was changed" in out and "web pages" in out
    assert "hub-token-value" not in out


async def test_setup_puts_everything_in_place(
    fake: FakeSprites, hub: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    asked = await admin_setup(fake)
    assert asked == [["sprites", "spend-limit", "set", HUB, "1", "-o", "acme"]]
    assert (hub / "lastfix/apps/web/out/index.html").read_text() == "<p>pages</p>"
    config = hub / ".config/lastfix"
    assert (config / "sprites-token").read_text() == "hub-token-value"
    stored = sprites_admin.parse_settings((config / "hub.env").read_text())
    assert stored["LASTFIX_OWNER_PASSPHRASE_SHA256"] == passphrase.digest(PHRASE)
    assert stored["LASTFIX_MODE"] == "sprites" and stored["LASTFIX_MAX_SANDBOXES"] == "2"
    assert stored["LASTFIX_GITHUB_REPO"] == "acme/shop"
    services = fake.sprites[HUB]["services"]
    assert set(services) == {"authoriser", "http"}
    assert "hub.env" in services["http"]["process"]["argv"][2]
    shown = "".join(capsys.readouterr())
    sent = str([body for _, _, body in fake.requests])
    for secret in (PHRASE, "hub-token-value", passphrase.digest(PHRASE)):
        assert secret not in shown and secret not in sent
    assert "on-hub doctor --live" in shown


async def test_setup_can_be_repeated_and_grants_stay_narrow(fake: FakeSprites, hub: Path) -> None:
    await admin_setup(fake)
    first = fake.sprites[HUB]["services"]["http"]["process"]["argv"][-1]
    fake.grants[0]["source"] = {"labels_all": ["somebody"]}
    fake.requests.clear()
    await admin_setup(fake, chosen={}, hub_token=None)
    assert not any(p.endswith("fs/write") for _, p, _ in fake.requests), "the pages are there"
    assert fake.sprites[HUB]["services"]["http"]["process"]["argv"][-1] == first
    assert list(fake.sprites) == [HUB]
    assert fake.sprites[HUB]["labels"] == ["lastfix-controller"]
    routes = {
        g["service_name"]: (g["source"]["labels_all"], g["target"]["labels_all"])
        for g in fake.grants
    }
    assert routes == {
        **{
            f"lastdrop{lane}": (["lastfix-controller"], ["sprite.cluster:default"])
            for lane in ("", "-2", "-3", "-4")
        },
        "authoriser": (["sprite.cluster:default"], ["lastfix-controller"]),
    }

    paid = sprites_admin.chosen_settings("claude", None, None)
    await admin_setup(fake, chosen=paid, hub_token=None)
    stored = sprites_admin.parse_settings((hub / ".config/lastfix/hub.env").read_text())
    assert stored["LASTFIX_MODEL"] == "claude-haiku-5-5"
    assert "LASTFIX_FREE_MODELS" not in stored and "LASTFIX_MODEL_RPD" not in stored
    assert stored["LASTFIX_GITHUB_REPO"] == "acme/shop"
    assert fake.sprites[HUB]["services"]["http"]["process"]["argv"][-1] != first


async def test_setup_stops_before_it_can_disturb_anything(fake: FakeSprites, hub: Path) -> None:
    with pytest.raises(SystemExit, match="LASTFIX_FREE_MODELS"):
        await admin_setup(fake, chosen={**FREE, "LASTFIX_MODEL": "some/paid"})
    fake.add("lfx-eval-exp-1-1", ["sprite.cluster:default"])
    with pytest.raises(SystemExit, match="may be running: lfx-eval-exp-1-1"):
        await admin_setup(fake)
    del fake.sprites["lfx-eval-exp-1-1"]
    with pytest.raises(SystemExit, match="no token yet"):
        await admin_setup(fake, hub_token=None)


async def test_the_code_arrives_once_for_each_commit(
    fake: FakeSprites, hub: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sprites_admin, "_install", INSTALL)
    run, skipped = sprites_admin._run, []

    async def without_pypi(api: Any, argv: Sequence[str], user: str | None = None) -> None:
        if argv[0].endswith(("python3", "/python", "/uv")):
            skipped.append(argv[-1])
            (hub / "lastfix/.venv").mkdir(exist_ok=True)
            return
        await run(api, argv, user)

    monkeypatch.setattr(sprites_admin, "_run", without_pypi)
    fake.add(HUB, ["lastfix-controller"])
    api = fake.lifecycle().api
    commit = sprites_admin._git("rev-parse", "HEAD").decode().strip()
    await sprites_admin._install(api, commit)
    assert (hub / "lastfix/backend/lastfix/__main__.py").is_file()
    assert (hub / "lastfix/.venv/lastfix-commit").read_text() == commit
    assert len(skipped) == 3
    fake.requests.clear()
    await sprites_admin._install(api, commit)
    assert len(fake.requests) == 1


async def test_a_file_above_the_limit_arrives_whole_in_parts(
    fake: FakeSprites, hub: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    await admin_setup(fake)
    monkeypatch.setattr(sprites_admin, "MAX_UPLOAD", 4)
    api, data = fake.lifecycle().api, bytes(range(10))
    await sprites_admin._send(api, f"{sprites_admin.HOME}/big", data, "a file")
    assert (hub / "big").read_bytes() == data
    assert not (hub / "big.part000").exists()


async def test_a_secret_never_travels_in_a_command(
    fake: FakeSprites, hub: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ran = []

    async def note(api: Any, argv: Sequence[str], user: str | None = None) -> None:
        ran.append((argv[0], user))
        (hub / ".config/lastfix").mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(sprites_admin, "_run", note)
    fake.add(HUB, ["lastfix-controller"])
    path = sprites_admin.TOKEN_FILE
    await SECRET(fake.lifecycle().api, path, "hub-token-value")
    stored = hub / ".config/lastfix/sprites-token"
    assert stored.read_text() == "hub-token-value" and stored.stat().st_mode & 0o777 == 0o600
    assert ran == [("mkdir", None), ("chown", "root")]


async def test_setup_leaves_a_stranger_with_our_name_alone(fake: FakeSprites) -> None:
    fake.add(HUB, [])
    with pytest.raises(SystemExit, match="without our label"):
        await admin_setup(fake)
    assert fake.grants == []


@pytest.mark.parametrize("kind", ["org", "prefix"])
def test_the_two_tokens_come_from_fly_and_both_are_limited(kind: str) -> None:
    asked = []

    def fly(args: Sequence[str]) -> str:
        asked.append(list(args))
        return f"token-{len(asked)}"

    assert sprites_admin.make_tokens(fly, "acme", hub=kind) == ("token-1", "token-2")
    assert "--name-prefix" not in asked[0] and asked[0][-2:] == ["--expiry", "2h"]
    assert asked[1][-4:] == ["--max-sprites", "120", "--expiry", "168h"]
    assert ("--name-prefix" in asked[1]) is (kind == "prefix")


def test_the_hubs_token_is_narrow_unless_asked() -> None:
    assert sprites_admin.parser().parse_args(["setup"]).hub_token == "prefix"


@pytest.mark.parametrize("line", ["PATH=/x", "LASTFIX_A B=1", "just words", "LASTFIX_X"])
def test_only_our_own_settings_are_taken(line: str) -> None:
    with pytest.raises(SystemExit):
        sprites_admin.parse_settings(line)
    text = "# note\nLASTFIX_MODEL='a b'\nLASTFIX_PORT=\n"
    assert sprites_admin.parse_settings(text) == {"LASTFIX_MODEL": "a b"}


async def test_a_command_on_the_hub_is_followed_to_its_end(
    fake: FakeSprites, hub: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    await admin_setup(fake)
    program = hub / "lastfix/.venv/bin/python"
    program.parent.mkdir(parents=True)
    program.write_text(
        '#!/bin/sh\necho "$2 $3 mode=$LASTFIX_MODE"; sleep 0.3; echo later; exit 3\n'
    )
    program.chmod(0o755)
    api = fake.lifecycle().api
    assert await sprites_admin.on_hub(api, ["doctor", "--live"], poll_s=0.1) == 3
    out = capsys.readouterr().out
    assert "lastfix doctor mode=sprites" in out and out.rstrip().endswith("later")
    await sprites_admin.on_hub(api, ["calibrate", "--yes"], poll_s=0.1)
    assert "lastfix.compose.calibrate --yes" in capsys.readouterr().out


@pytest.mark.parametrize("code", [0, 2])
async def test_a_report_is_exported_while_the_server_is_down(
    fake: FakeSprites,
    hub: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    code: int,
) -> None:
    await admin_setup(fake)
    program = hub / "lastfix/.venv/bin/python"
    program.parent.mkdir(parents=True)
    program.write_text(f'#!/bin/sh\n[ "$3" = serve ] && exit 0\necho "ran $3 $4 $5"; exit {code}\n')
    program.chmod(0o755)
    # Here the end of the server also stands for its new start, which Fly.io does by itself.
    started = fake.sprites[HUB]["services"]["http"]["process"]["argv"]
    again = f"cd {sprites_admin.APP} && {shlex.join(started)}"
    monkeypatch.setattr(sprites_admin, "END_SERVER", ["sh", "-c", again])
    api = fake.lifecycle().api
    await sprites_admin.publish(api, "exp_1", yes=False)
    assert "Nothing was changed" in capsys.readouterr().out
    if code:
        with pytest.raises(SystemExit, match="Nothing was exported"):
            await sprites_admin.publish(api, "exp_1", yes=True, wait_s=2)
    else:
        await sprites_admin.publish(api, "exp_1", yes=True, wait_s=2)
    assert "ran export-demo exp_1 --yes" in capsys.readouterr().out
    assert not (hub / ".config/lastfix/export-next").exists()
    with pytest.raises(SystemExit, match="not the id"):
        await sprites_admin.publish(api, "exp 1; ls", yes=True)


async def test_an_interrupted_command_is_told_to_stop(fake: FakeSprites, hub: Path) -> None:
    await admin_setup(fake)
    program = hub / "lastfix/.venv/bin/python"
    program.parent.mkdir(parents=True)
    ended = hub / "ended"
    program.write_text(
        f"#!/bin/sh\ntrap 'echo yes >{ended}; exit 1' TERM\nwhile :; do sleep 0.05; done\n"
    )
    program.chmod(0o755)
    task = asyncio.create_task(sprites_admin.on_hub(fake.lifecycle().api, ["serve"], poll_s=0.05))
    await asyncio.sleep(0.5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    async with asyncio.timeout(5):
        while not ended.exists():  # noqa: ASYNC110, ASYNC240
            await asyncio.sleep(0.05)


async def test_teardown_removes_only_our_own(
    fake: FakeSprites, capsys: pytest.CaptureFixture[str]
) -> None:
    fake.add("lfx-tmpl-exp-1", ["sprite.cluster:default"])
    fake.add(HUB, ["lastfix-controller"])
    fake.add("lfx-cand-exp-1-1", ["sprite.cluster:default"])
    fake.add("lfx-notes", [])
    fake.add("somebody", ["sprite.cluster:default"])
    fake.grants = [*sprites_admin.grants(False), {"id": "theirs", "service_name": "db"}]
    api = fake.lifecycle().api

    await sprites_admin.teardown(api, yes=False, keep_hub=False)
    assert len(fake.sprites) == 5 and len(fake.grants) == 6
    await sprites_admin.teardown(api, yes=True, keep_hub=True)
    assert set(fake.sprites) == {HUB, "lfx-notes", "somebody"}
    assert len(fake.grants) == 6
    await sprites_admin.teardown(api, yes=True, keep_hub=False)
    assert set(fake.sprites) == {"lfx-notes", "somebody"}
    assert [g["id"] for g in fake.grants] == ["theirs"]
    deleted = [p.rsplit("/", 1)[-1] for m, p, _ in fake.requests if m == "DELETE"]
    names = [d for d in deleted if d.startswith("lfx-") or d == HUB]
    assert names == ["lfx-cand-exp-1-1", "lfx-tmpl-exp-1", HUB]
    await sprites_admin.teardown(api, yes=True, keep_hub=False)
    assert "nothing of Last Fix Standing's" in capsys.readouterr().out


def test_only_the_marked_server_is_ended(tmp_path: Path) -> None:
    note = tmp_path / "server.pid"
    end = [str(note) if part == sprites_admin.SERVER_NOTE else part for part in END_SERVER]
    start = f'export {sprites_admin.SERVER_MARK}; echo "$$" >"$0"; exec sleep 60'
    server = subprocess.Popen(["sh", "-c", start, str(note)])
    stranger = subprocess.Popen(["sleep", "60"])
    try:
        while b"sleep" not in Path(f"/proc/{server.pid}/cmdline").read_bytes()[:6]:
            time.sleep(0.01)
        assert subprocess.run(end, check=False).returncode == 0
        assert server.wait(5) == -signal.SIGTERM
        note.write_text(str(stranger.pid))
        assert subprocess.run(end, check=False).returncode != 0
        assert stranger.poll() is None
    finally:
        for process in (server, stranger):
            process.kill()
            process.wait()
