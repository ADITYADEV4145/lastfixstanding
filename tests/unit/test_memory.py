from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from forkcast.contracts import models as m
from forkcast.memory.local import LocalFailureMemory, UnverifiedFailure
from forkcast.orchestrator.store import Store

ORPHAN = m.InvariantId.CHARGES_MATCH_ORDERS
OVERSELL = m.InvariantId.SALES_WITHIN_STOCK


def record(project: str = "prj_1", **fields: Any) -> m.FailureRecord:
    values: dict[str, Any] = {
        "project_id": project,
        "description": "Flash sale: more sold than was in stock",
        "architecture": "asyncio lock in one process",
        "scenario": m.ScenarioParams(server_workers=2),
        "case_id": "flash",
        "result_id": "res_1",
        "experiment_id": m.new_id("exp"),
        "candidate_id": "mutex",
        "invariant": OVERSELL,
        "observed": "3 confirmed orders for 1 unit",
        "verified": True,
        "mode": m.ExecutionMode.FAKE,
    }
    return m.FailureRecord(**{**values, **fields})


@pytest.fixture
def memory(tmp_path: Path) -> LocalFailureMemory:
    return LocalFailureMemory(Store(tmp_path / "f.db"))


async def test_only_verified_failures_are_saved(memory: LocalFailureMemory) -> None:
    with pytest.raises(UnverifiedFailure):
        await memory.save(record(verified=False))
    assert await memory.search("prj_1", "several worker processes oversold") == []


async def test_search_explains_itself(memory: LocalFailureMemory) -> None:
    crash = record(
        description="Crash while the charge was outstanding",
        scenario=m.ScenarioParams(buyers=1, restart_during_auth=True),
        case_id="crash",
        invariant=ORPHAN,
        observed="1 charge without an order",
    )
    await memory.save(record())
    await memory.save(crash)
    found = await memory.search("prj_1", "What if the server is restarted after a crash?")
    assert [f.record.case_id for f in found] == ["crash"]
    assert found[0].match_type == "structured"
    assert "restart during authorisation" in found[0].reason
    found = await memory.search("prj_1", "oversold with multiple worker processes")
    assert found[0].record.case_id == "flash"
    assert await memory.search("prj_1", "change the colour of the button") == []


async def test_projects_and_modes_are_kept_apart(tmp_path: Path) -> None:
    store = Store(tmp_path / "f.db")
    memory = LocalFailureMemory(store, m.ExecutionMode.LOCAL)
    await memory.save(record())
    await memory.save(record("prj_2", mode=m.ExecutionMode.LOCAL))
    assert await memory.search("prj_1", "concurrent race") == []
    assert len(await memory.search("prj_2", "concurrent race")) == 1


async def test_repeats_take_one_place_and_the_limit_holds(memory: LocalFailureMemory) -> None:
    for _ in range(3):
        await memory.save(record())
    for workers in (1, 3, 4):
        await memory.save(record(scenario=m.ScenarioParams(server_workers=workers)))
    assert len(await memory.search("prj_1", "concurrent race")) == 4
    assert len(await memory.search("prj_1", "concurrent race", limit=2)) == 2


async def test_records_are_listed_newest_first(memory: LocalFailureMemory) -> None:
    first, second = record(case_id="one"), record(case_id="two")
    for item in (first, second, record("prj_2")):
        await memory.save(item)
    assert await memory.list_records("prj_1") == [second, first]


async def test_similar_scenarios(memory: LocalFailureMemory) -> None:
    await memory.save(record(scenario=m.ScenarioParams(buyers=2, auth_latency_ms=500)))
    await memory.save(record(case_id="near", scenario=m.ScenarioParams(server_workers=2)))
    found = await memory.similar("prj_1", m.ScenarioParams(server_workers=2), OVERSELL)
    assert [f.record.case_id for f in found] == ["near", "flash"]
    assert found[0].score == 1.0
    assert await memory.similar("prj_1", m.ScenarioParams(), ORPHAN) == []


async def test_saved_text_is_redacted(memory: LocalFailureMemory) -> None:
    await memory.save(record(observed="concurrent race for me@example.com"))
    found = await memory.search("prj_1", "concurrent race")
    assert "example.com" not in found[0].model_dump_json()
