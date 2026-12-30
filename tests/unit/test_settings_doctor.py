from __future__ import annotations

import socket
from pathlib import Path
from typing import Any

import pytest
from forkcast.__main__ import main
from forkcast.compose.doctor import describe, examine
from forkcast.settings import VARIABLES, Settings


@pytest.fixture(autouse=True)
def nothing_configured(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (*VARIABLES, "FORKCAST_SPRITES_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("FORKCAST_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FORKCAST_WEB_DIR", str(tmp_path / "web"))

    def refuse(*_: Any) -> None:
        raise AssertionError("the doctor tried to open a connection")

    monkeypatch.setattr(socket.socket, "connect", refuse)


def table(capsys: pytest.CaptureFixture[str]) -> dict[str, str]:
    rows = {}
    for line in capsys.readouterr().out.splitlines():
        for state in ("ok", "missing", "not tested"):
            if line.startswith(state + " "):
                rows[line.removeprefix(state).strip().split(":")[0]] = state
    return rows


def test_a_rehearsal_needs_nothing_else(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["doctor", "--mode", "rehearsal"]) == 0
    rows = table(capsys)
    assert rows["rehearsal patches"] == rows["source commit"] == rows["data folder"] == "ok"
    assert rows["web pages"] == rows["owner passphrase"] == "missing"
    assert rows["PyPI"] == "not tested"
    assert "Fly.io" not in rows
    assert not (tmp_path / "data").exists()


def test_local_mode_misses_an_agent(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["doctor"]) == 1
    rows = table(capsys)
    assert rows["coding agent"] == rows["planner"] == "missing"
    assert rows["isolation"] == "not tested"


def test_sprites_mode_never_claims_a_connection(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["doctor", "--mode", "sprites"]) == 1
    rows = table(capsys)
    assert rows["coding agent"] == rows["planner"] == rows["Sprites token"] == "missing"
    assert rows["Fly.io"] == rows["connectors"] == "not tested"


def test_the_token_file_has_to_be_private_and_is_never_shown(tmp_path: Path) -> None:
    token = tmp_path / "token"
    token.write_text("example-token-value\n")
    settings = Settings.from_env({"FORKCAST_SPRITES_TOKEN_FILE": str(token)}, mode="sprites")

    def state() -> str:
        checks = examine(settings, {})
        assert "example-token-value" not in describe(settings, checks)
        return next(c.state for c in checks if c.what == "Sprites token")

    token.chmod(0o644)
    assert state() == "missing"
    token.chmod(0o600)
    assert state() == "ok"
    token.write_text("\n")
    assert state() == "missing"


def test_an_agent_that_costs_money_needs_a_limit() -> None:
    env = {"FORKCAST_CODING_AGENT": "codex", "FORKCAST_AGENT_ENV": "NOT_SET_ANYWHERE"}
    checks = {c.what: c for c in examine(Settings.from_env(env), {})}
    assert checks["model budget"].state == checks["agent variables"].state == "missing"
    assert checks["model"].state == "not tested"
    assert checks["planning budget"].state == "missing"
    assert "before you approve" in checks["planning budget"].detail
    env["FORKCAST_MAX_MODEL_USD"] = "1"
    assert "model budget" not in {c.what for c in examine(Settings.from_env(env), {})}


def test_planning_is_off_until_an_amount_is_allowed() -> None:
    env = {"FORKCAST_CODING_AGENT": "claude-code", "FORKCAST_MODE": "sprites"}

    def look(**more: str) -> tuple[str, str]:
        checks = {c.what: c for c in examine(Settings.from_env({**env, **more}), {})}
        return checks["planning budget"].state, checks["planner"].detail

    assert look() == ("missing", "cli, in a Sprite of its own that is made before any approval")
    assert look(FORKCAST_PLANNING_USD="0")[0] == "missing"
    assert look(FORKCAST_PLANNING_USD="0.5", FORKCAST_PLANNER_PLACE="hub") == (
        "ok",
        "cli, on the hub, through a second connection",
    )


def test_live_checks_are_for_the_hub(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["doctor", "--live"]) == 2
    assert main(["doctor", "--yes"]) == 2
    assert "belongs to --live" in capsys.readouterr().err


def test_wrong_settings_end_with_a_plain_message(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FORKCAST_PORT", "sesame")
    assert main(["doctor"]) == 2
    err = capsys.readouterr().err
    assert "FORKCAST_PORT" in err and "sesame" not in err
