from __future__ import annotations

import asyncio
import sqlite3
import threading
from pathlib import Path

import pytest
from forkcast.contracts import models as m
from forkcast.orchestrator.migrations import MIGRATIONS
from forkcast.orchestrator.store import InvalidTransition, Store, StoreError
from test_orchestrator_support import COMMIT, Lab

S = m.ExperimentState


async def _draft(lab: Lab) -> str:
    return (await lab.planned()).spec.experiment_id


async def test_state_and_event_commit_together(tmp_path: Path) -> None:
    lab = Lab(tmp_path)
    experiment_id = await _draft(lab)
    store = lab.engine.store
    before = store.last_seq(experiment_id)
    with pytest.raises(RuntimeError), store.tx() as tx:
        tx.move(experiment_id, S.APPROVED)
        raise RuntimeError("the process died here")
    assert store.state(experiment_id) is S.APPROVAL_REQUIRED
    assert store.last_seq(experiment_id) == before
    assert len(store.events_after(experiment_id, 0, 100)) == before


async def test_every_forbidden_transition_is_refused(tmp_path: Path) -> None:
    lab = Lab(tmp_path)
    experiment_id = await _draft(lab)
    store = lab.engine.store
    for source, allowed in m.EXPERIMENT_TRANSITIONS.items():
        store._db.execute("UPDATE experiments SET state = ?", (source.value,))
        for target in m.ExperimentState:
            if target in allowed:
                continue
            with pytest.raises(InvalidTransition), store.tx() as tx:
                tx.move(experiment_id, target)
        assert store.state(experiment_id) is source


async def test_every_forbidden_candidate_transition_is_refused(tmp_path: Path) -> None:
    lab = Lab(tmp_path)
    experiment_id = await _draft(lab)
    store = lab.engine.store
    for source, allowed in m.CANDIDATE_TRANSITIONS.items():
        timeline = m.Timeline(
            experiment_id=experiment_id,
            role=m.TimelineRole.CANDIDATE,
            candidate_id="x",
            mode=m.ExecutionMode.FAKE,
            base_commit=COMMIT,
            state=source,
        )
        with store.tx() as tx:
            tx.add_timeline(timeline)
        for target in m.CandidateState:
            if target not in allowed:
                with pytest.raises(InvalidTransition), store.tx() as tx:
                    tx.update_timeline(timeline.timeline_id, to=target)


async def test_events_stay_gapless_under_concurrent_writers(tmp_path: Path) -> None:
    lab = Lab(tmp_path)
    experiment_id = await _draft(lab)
    store = lab.engine.store
    start = store.last_seq(experiment_id)

    def write(worker: int) -> None:
        for n in range(40):
            try:
                with store.tx() as tx:
                    tx.event(experiment_id, m.EventType.WORKER_LOG, f"{worker}:{n}")
                    if n % 5 == 0:
                        raise KeyError
            except KeyError:
                pass

    threads = [threading.Thread(target=write, args=(w,)) for w in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    seen = [e.seq for e in store.events_after(experiment_id, 0, 10_000)]
    assert seen == list(range(1, start + 6 * 32 + 1))


async def test_waiters_wake_on_commit_and_time_out(tmp_path: Path) -> None:
    lab = Lab(tmp_path)
    experiment_id = await _draft(lab)
    store = lab.engine.store
    seq = store.last_seq(experiment_id)
    waiting = asyncio.create_task(store.wait_for_event(experiment_id, seq, 5))
    await asyncio.sleep(0)
    with store.tx() as tx:
        tx.event(experiment_id, m.EventType.WORKER_LOG, "hello")
    assert await asyncio.wait_for(waiting, 1)
    assert await store.wait_for_event(experiment_id, seq, 0.01), "it was already there"
    assert not await store.wait_for_event(experiment_id, seq + 1, 0.01)
    assert store._waiters == {}


async def test_events_hold_no_secrets(tmp_path: Path) -> None:
    lab = Lab(tmp_path)
    experiment_id = await _draft(lab)
    token = "ghp_" + "a" * 30
    with lab.engine.store.tx() as tx:
        event = tx.event(
            experiment_id,
            m.EventType.WORKER_LOG,
            f"using {token}",
            data={"deep": [{"x": f"key {token}"}]},
        )
    assert token not in event.model_dump_json()


def test_a_second_controller_is_kept_out(tmp_path: Path) -> None:
    first = Store(tmp_path / "f.db")
    with pytest.raises(StoreError, match="another controller"):
        Store(tmp_path / "f.db")
    first.close()
    Store(tmp_path / "f.db").close()


def test_migrations_run_once_and_a_newer_database_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "f.db"
    Store(path).close()
    Store(path).close()
    db = sqlite3.connect(path)
    assert db.execute("SELECT COUNT(*) FROM schema_migrations").fetchone() == (len(MIGRATIONS),)
    assert db.execute("PRAGMA journal_mode").fetchone() == ("wal",)
    db.execute("INSERT INTO schema_migrations VALUES (999, 'later')")
    db.commit()
    db.close()
    with pytest.raises(StoreError, match="newer version"):
        Store(path)


async def test_a_sandbox_name_cannot_move_between_experiments(tmp_path: Path) -> None:
    lab = Lab(tmp_path)
    first = await _draft(lab)
    second = await _draft(lab)

    def ref(experiment_id: str) -> m.SandboxRef:
        return m.SandboxRef(
            name="box",
            sandbox_id="1",
            mode=m.ExecutionMode.FAKE,
            workdir="/w",
            experiment_id=experiment_id,
            role="candidate",
        )

    store = lab.engine.store
    with store.tx() as tx:
        tx.record_sandbox(ref(first))
    with pytest.raises(StoreError), store.tx() as tx:
        tx.record_sandbox(ref(second))
