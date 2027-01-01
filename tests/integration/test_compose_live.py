"""The live checks and the calibration against the mocked API, with the real shop behind it.

FakeSprites runs every command in a local folder, so this proves the checks and says nothing about
Fly.io.
"""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from lastfix.compose.calibrate import calibrate, describe, project
from lastfix.compose.live import Live, Stop
from lastfix.compose.minds import Minds
from lastfix.compose.probe import Rig, head_commit
from lastfix.compose.rejudge import rejudge, table
from lastfix.connectors.gateway import ConnectorFinder
from lastfix.lifecycle import RuntimeSettings, sprites_evaluator
from lastfix.lifecycle.assembly import INSTALL_VARIABLES
from lastfix.settings import Settings
from lastfix.workers.chat import RequestLog

from tests.integration.test_lastdrop_sprites_mock import HUB, ServiceNetwork, free_ports
from tests.unit.test_eval_support import ROOT, needs_git
from tests.unit.test_lifecycle_support import FakeSprites, LinkedUv, refusal
from tests.unit.test_workers_chat import Endpoint, openai_calls, openai_text

pytestmark = needs_git
GATEWAY_LIST = "http://sprite.internal/v1/gateway/list"
FREE = {
    "LASTFIX_MODE": "sprites",
    "LASTFIX_CODING_AGENT": "lastfix-loop",
    "LASTFIX_MODEL_KIND": "openrouter",
    "LASTFIX_MODEL": "some/model:free",
    "LASTFIX_FREE_MODELS": "some/model:free",
    "LASTFIX_MODEL_METERED": "false",
    "LASTFIX_PLANNING_USD": "0",
    "LASTFIX_GITHUB_REPO": "acme/shop",
}
FINDER = """#!/bin/sh
[ -f "$0.$3" ] || exit 1
echo "{\\"match\\": \\"connected\\", \\"connector\\": {\\"gateway_base_url\\":
  \\"http://sprite.internal/v1/gateway/$3/c1\\"}}"
"""


@pytest.fixture
def fake(tmp_path: Path) -> FakeSprites:
    return FakeSprites(tmp_path / "fly")


@pytest.fixture
async def rig(fake: FakeSprites) -> AsyncIterator[Rig]:
    life = fake.lifecycle()
    ports = free_ports(3)
    shop = {"lastdrop": ports[0], "lastdrop-2": ports[1]}
    fake.aliases[HUB] = f"http://127.0.0.1:{ports[2]}"
    # The machine that runs the tests may be online, or be a Sprite with connectors of its own.
    nobody = f"http://127.0.0.1:{free_ports(1)[0]}"
    fake.aliases |= dict.fromkeys(("https://example.com", GATEWAY_LIST), nobody)
    evaluator = sprites_evaluator(
        life,
        ROOT,
        authoriser_port=ports[2],
        settings=RuntimeSettings(
            bind_host="127.0.0.1", service=lambda lane: list(shop.items())[lane]
        ),
        http=lambda base: httpx.AsyncClient(base_url=base, transport=ServiceNetwork(shop)),
    )
    install = {name: os.environ[name] for name in INSTALL_VARIABLES if name in os.environ}
    builder = LinkedUv(life, ROOT, fixture_digest=evaluator.fixture_digest, install_env=install)
    rig = Rig(life, builder, evaluator, authoriser_port=ports[2])
    yield rig
    await rig.close()


class Desk:
    """One set of live checks with everything around it, and what it said."""

    def __init__(self, tmp_path: Path, rig: Rig, model: Endpoint | None = None, **env: str) -> None:
        self.said: list[str] = []
        self.finder = tmp_path / "sprite-env"
        self.finder.write_text(FINDER)
        self.finder.chmod(0o755)
        for name in ("github", "openrouter"):
            self.connect(name)
        env = {**FREE, "LASTFIX_DATA_DIR": str(tmp_path / "data"), **env}
        settings = Settings.from_env(env)
        end = model or Endpoint(openai_calls(("ready", {"word": "yes"})))
        self.endpoint = end
        chat = end.model(RequestLog(per_day=50))
        self.live = Live(
            settings,
            env,
            rig,
            Minds(chat=chat),
            ConnectorFinder(str(self.finder)),
            self.said.append,
            hub_url=HUB,
        )

    def connect(self, name: str, there: bool = True) -> None:
        mark = Path(f"{self.finder}.{name}")
        mark.touch() if there else mark.unlink()

    @property
    def text(self) -> str:
        return "\n".join(self.said)

    def receipt(self) -> dict[str, Any]:
        path = self.text.rsplit("Receipt: ", 1)[1]
        found: dict[str, Any] = json.loads(Path(path).read_text())
        return found


async def test_everything_passes_and_nothing_is_left(
    fake: FakeSprites, rig: Rig, tmp_path: Path
) -> None:
    desk = Desk(tmp_path, rig)
    assert await desk.live.run(yes=True), desk.text
    assert fake.sprites == {}
    receipt = desk.receipt()
    assert receipt["passed"] and [s["ok"] for s in receipt["steps"]] == [True] * 8
    assert {"network rules on a fork", "services on a fork", "own checkpoint id"} <= set(
        receipt["settled"]
    )
    assert {"exec", "fork", "create", "checkpoint", "delete"} <= set(
        receipt["typical_call_seconds"]
    )
    assert "read from its database" in desk.text
    assert len(desk.endpoint.requests) == 1


async def test_without_a_yes_nothing_is_made_and_no_model_is_asked(
    fake: FakeSprites, rig: Rig, tmp_path: Path
) -> None:
    desk = Desk(tmp_path, rig)
    assert not await desk.live.run(yes=False)
    assert {method for method, _, _ in fake.requests} == {"GET"}
    assert desk.endpoint.requests == [] and "Add --yes" in desk.text


@pytest.mark.parametrize(
    ("what", "step", "fix"),
    [
        ("token", "[1/", "Make a new token"),
        ("connector", "[2/", "set its name prefix to lastfix-hub"),
        ("model", "[3/", "Check the connector"),
        ("no tools", "[3/", "Check the connector"),
        ("planning", "[3/", "Set LASTFIX_PLANNING_USD"),
        ("capacity", "[4/", "When something"),
    ],
)
async def test_it_stops_at_the_first_failure_with_a_fix(
    fake: FakeSprites, rig: Rig, tmp_path: Path, what: str, step: str, fix: str
) -> None:
    model = None
    more = {}
    if what == "token":
        fake.plan("GET", "/sprites", refusal(401, "unauthorized"))
    if what == "model":
        model = Endpoint(httpx.Response(402, json={}))
    if what == "no tools":
        model = Endpoint(openai_text("yes"))
    if what == "planning":
        more = {"LASTFIX_PLANNING_USD": ""}
    if what == "capacity":
        fake.plan("POST", "/sprites", refusal(402, "free_plan_limit"))
    desk = Desk(tmp_path, rig, model, **more)
    if what == "connector":
        desk.connect("openrouter", False)
    assert not await desk.live.run(yes=True)
    failed = next(i for i, line in enumerate(desk.said) if "FAILED" in line)
    assert desk.said[failed - 1].startswith(step)
    assert fix in desk.said[failed + 1]
    assert not any(line.startswith("[") for line in desk.said[failed:])
    assert fake.sprites == {} and not desk.receipt()["passed"]


async def test_a_program_in_the_candidate_needs_a_connector_closed_to_the_hub(
    rig: Rig, tmp_path: Path
) -> None:
    desk = Desk(
        tmp_path,
        rig,
        LASTFIX_CODING_AGENT="claude-code",
        LASTFIX_MODEL_KIND="openrouter",
    )
    with pytest.raises(Stop) as caught:
        await desk.live.connectors()
    assert "admits lastfix-hub" in caught.value.problem and "lfx-cand-" in caught.value.fix
    desk = Desk(tmp_path, rig, LASTFIX_CODING_AGENT="claude-code")
    desk.connect("openrouter", False)
    assert "closed to lastfix-hub, as it should be" in await desk.live.connectors()

    class Planner:
        model_id: str | None = "some-model"
        answer = "ready"

        async def complete(self, system: str, prompt: str, timeout_s: float) -> str:
            return self.answer

    planner = Planner()
    desk.live.minds = Minds(planner=planner)
    assert "some-model answered" in await desk.live.model()
    assert "model connector from a candidate" in desk.live.settled
    planner.answer = " "
    with pytest.raises(Stop, match="answered with nothing"):
        await desk.live.model()


@pytest.mark.parametrize(("listed", "passes"), [("github openrouter", False), ("", True)])
async def test_a_connector_that_a_fork_could_use_stops_everything(
    fake: FakeSprites, rig: Rig, tmp_path: Path, listed: str, passes: bool
) -> None:
    body = json.dumps({"available": [], "connections": [{"provider": p} for p in listed.split()]})

    async def reply(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.readuntil(b"\r\n\r\n")
        writer.write(f"HTTP/1.0 200 OK\r\nContent-Length: {len(body)}\r\n\r\n{body}".encode())
        await writer.drain()
        writer.close()

    async with await asyncio.start_server(reply, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        fake.aliases[GATEWAY_LIST] = f"http://127.0.0.1:{port}"
        desk = Desk(tmp_path, rig)
        assert await desk.live.run(yes=True) is passes, desk.text
    assert ("can use these connectors: github, openrouter" in desk.text) is not passes
    assert fake.sprites == {}


async def test_a_hub_that_cannot_be_reached_names_the_setting(
    fake: FakeSprites, rig: Rig, tmp_path: Path
) -> None:
    fake.aliases[HUB] = f"http://127.0.0.1:{free_ports(1)[0]}"
    desk = Desk(tmp_path, rig)
    assert not await desk.live.run(yes=True)
    host = "LASTFIX_INTERNAL_HOSTS=authoriser--lastfix-hub.sprite.internal"
    assert "[6/8]" in desk.text and host in desk.text
    assert fake.sprites == {}


async def test_the_calibration_measures_the_shop_and_projects_a_run(
    fake: FakeSprites, rig: Rig
) -> None:
    receipt = await calibrate(rig, head_commit(), trials_wanted=3, agent_s=300)
    assert fake.sprites == {}
    assert receipt["usable"] and receipt["model_used"] is None
    assert len(receipt["results"]) == len(rig.evaluator.initial_cases())
    assert "fail" in {r["verdict"] for r in receipt["results"]}
    plan = receipt["projection"]["2_slots"]
    assert plan["minutes"] > receipt["projection"]["4_slots"]["minutes"] > 5
    assert plan["suggested_wall_clock_seconds"] % 60 == 0
    text = describe(receipt)
    assert "projected" in text and "model's cost is not in this" in text
    broken = {**receipt, "usable": False}
    assert "nothing is projected" in describe(broken)


async def test_finished_patches_can_be_judged_again_without_a_model(
    fake: FakeSprites, rig: Rig
) -> None:
    """The two patches that an agent wrote on Fly.io on January 1, 2027."""
    folder = ROOT / "docs" / "runs" / "2027-01-01"
    patches = {name: (folder / f"{name}.patch").read_bytes() for name in ("atomic", "two-phase")}
    receipt = await rejudge(rig, head_commit(), patches, 1)
    assert fake.sprites == {}
    assert receipt["infrastructure_errors"] == [] and receipt["model_used"] is None
    passed = {
        name: sum(case["passed"][name] for case in receipt["cases"]) for name in receipt["verdicts"]
    }
    assert passed["atomic"] == len(receipt["cases"]), table(receipt)
    assert passed["two-phase"] < passed["atomic"]
    assert "| atomic |" in table(receipt)


def test_a_slower_service_makes_a_longer_and_dearer_run() -> None:
    def of(trial_s: float) -> dict[str, float]:
        return project(template_s=90, fork_s=8, trial_s=trial_s, trials=3, agent_s=120, slots=2)

    fast, slow = of(2), of(6)
    assert fast["minutes"] < slow["minutes"]
    assert fast["fly_usd_at_most"] < slow["fly_usd_at_most"]
    assert slow["suggested_wall_clock_seconds"] <= 3600
