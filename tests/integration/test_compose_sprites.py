"""Putting sprites mode together. Nothing here reaches Fly.io, so it proves only the wiring."""

from __future__ import annotations

import socket
from pathlib import Path
from typing import Any

import pytest
from forkcast.compose import compose
from forkcast.contracts.models import ExecutionMode
from forkcast.lifecycle import SpritesLifecycle
from forkcast.settings import Settings


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    def refuse(*_: Any) -> None:
        raise AssertionError("composing opened a connection")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    token = tmp_path / "token"
    token.write_text("example-token-value\n")
    return {
        "FORKCAST_MODE": "sprites",
        "FORKCAST_DATA_DIR": str(tmp_path / "data"),
        "FORKCAST_SPRITES_TOKEN_FILE": str(token),
        "FORKCAST_CODING_AGENT": "claude-code",
        "FORKCAST_GITHUB_REPO": "acme/shop",
        "FORKCAST_SPRITE_ENV": "no-such-program",
    }


async def test_a_hub_without_connectors_still_starts(env: dict[str, str]) -> None:
    composition = await compose(Settings.from_env(env), env)
    try:
        parts = composition.engine._parts
        assert composition.engine.mode is ExecutionMode.SPRITES
        assert isinstance(parts.lifecycle, SpritesLifecycle)
        assert parts.issues is not None
        assert parts.agent is None and parts.plan_model is None
        await composition.engine.start()
        assert await composition.engine.latest_demo() is None
        items = {i.name: i.state.value for i in await composition.engine.capabilities()}
        assert "tested" not in items.values() and "connected" not in items.values()
        assert "example-token-value" not in repr(composition)
    finally:
        await composition.close()
