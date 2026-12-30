"""Putting sprites mode together. Nothing here reaches Fly.io, so it proves only the wiring."""

from __future__ import annotations

import socket
from pathlib import Path
from typing import Any

import pytest
from forkcast.compose import SetupError, compose, head_commit
from forkcast.contracts.interfaces import EngineError
from forkcast.contracts.models import Budget, ExecutionMode, PlanRequest, ProjectCreate
from forkcast.lifecycle import SpritesLifecycle
from forkcast.planner.sandboxed import SandboxPlanModel
from forkcast.settings import Settings
from forkcast.workers.loop import ADAPTER, contract_knows_the_loop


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


async def test_an_empty_variable_counts_as_not_set(env: dict[str, str]) -> None:
    """A copied example file sets every name to nothing."""
    env |= {"FORKCAST_SPRITES_BASE_URL": "", "FORKCAST_SPRITES_API_VERSION": ""}
    composition = await compose(Settings.from_env(env), env)
    try:
        config = composition.engine._parts.lifecycle.api.config  # type: ignore[attr-defined]
        assert config.base_url == "https://api.sprites.dev/v1"
        assert config.api_version == "2026-12-01"
    finally:
        await composition.close()
    with pytest.raises(SetupError, match="TOKEN_FILE"):
        empty = {**env, "FORKCAST_SPRITES_TOKEN_FILE": ""}
        await compose(Settings.from_env(empty), empty)


@pytest.mark.skipif(not contract_knows_the_loop(), reason="AgentRun.adapter lacks forkcast-loop")
async def test_the_built_in_agent_keeps_candidates_away_from_the_model(
    env: dict[str, str],
) -> None:
    env |= {
        "FORKCAST_CODING_AGENT": ADAPTER,
        "FORKCAST_MODEL_KIND": "openrouter",
        "FORKCAST_MODEL": "a/b:free",
        "FORKCAST_FREE_MODELS": "a/b:free",
        "FORKCAST_MODEL_METERED": "false",
        "FORKCAST_MODEL_RPD": "50",
        "FORKCAST_LOOP_REQUESTS": "40",
        "FORKCAST_PLANNING_USD": "0",
    }
    composition = await compose(Settings.from_env(env), env)
    try:
        engine = composition.engine
        parts = engine._parts
        assert parts.agent is not None and parts.agent.adapter == ADAPTER
        assert parts.templates._policy == [{"domain": "*", "action": "deny"}]  # type: ignore[attr-defined]
        project = await engine.create_project(
            "owner", ProjectCreate(repo_owner="a", repo_name="b", allowed_revision=head_commit())
        )

        async def refused(fixes: int) -> str:
            body = PlanRequest(
                project_id=project.project_id,
                goal="Do not oversell",
                budget=Budget(max_candidates=fixes),
            )
            with pytest.raises(EngineError) as caught:
                await engine.plan(body)
            return caught.value.message

        assert "84 model requests, and 50 are left" in await refused(2)
        assert "only be used from inside a Fly.io Sprite" in await refused(1)
    finally:
        await composition.close()


async def test_a_hub_without_connectors_still_starts(env: dict[str, str]) -> None:
    composition = await compose(Settings.from_env(env), env)
    try:
        parts = composition.engine._parts
        assert composition.engine.mode is ExecutionMode.SPRITES
        assert isinstance(parts.lifecycle, SpritesLifecycle)
        assert parts.issues is not None
        # The connector is looked up in the candidate, so nothing is known of it yet.
        assert parts.agent is not None and isinstance(parts.plan_model, SandboxPlanModel)
        assert parts.templates._policy == [  # type: ignore[attr-defined]
            {"domain": "*", "action": "deny"},
            {"domain": "sprite.internal", "action": "allow"},
        ]
        await composition.engine.start()
        assert await composition.engine.latest_demo() is None
        items = {i.name: i.state.value for i in await composition.engine.capabilities()}
        assert "tested" not in items.values() and "connected" not in items.values()
        assert "example-token-value" not in repr(composition)
    finally:
        await composition.close()
