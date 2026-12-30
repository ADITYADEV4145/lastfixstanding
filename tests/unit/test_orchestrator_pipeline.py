from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from forkcast.contracts import models as m
from forkcast.contracts.interfaces import (
    CapacityExceeded,
    LifecycleError,
    TransientLifecycleError,
)
from forkcast.orchestrator.config import EngineConfig
from test_orchestrator_support import APP, FAST, FakeAgent, Lab, case, writes

S = m.ExperimentState
C = m.CandidateState


def states(view: m.ExperimentView) -> dict[tuple[str, str], str]:
    return {(t.role.value, t.candidate_id): t.state.value for t in view.timelines}


def kinds(events: list[m.Event]) -> list[str]:
    return [e.type.value for e in events]


@pytest.mark.parametrize("slots", [2, 3, 6])
async def test_a_full_experiment(tmp_path: Path, slots: int) -> None:
    lab = Lab(tmp_path)
    view = await lab.finished(max_live_sandboxes=slots)
    experiment_id = view.spec.experiment_id

    assert view.state is S.COMPLETED and view.error is None
    assert view.decision is not None
    assert view.decision.recommended_candidate == "conditional-stock-update"
    assert states(view) == {
        ("control", "control"): "rejected",
        ("candidate", "conditional-stock-update"): "qualified",
        ("candidate", "in-process-mutex"): "rejected",
        ("evaluation", "conditional-stock-update"): "qualified",
        ("evaluation", "in-process-mutex"): "rejected",
    }
    assert lab.lifecycle.live == {}
    assert lab.lifecycle.peak <= slots

    events = lab.events(experiment_id)
    assert [e.seq for e in events] == list(range(1, len(events) + 1))
    assert view.last_event_seq == len(events)
    assert events[-1].data["to"] == "completed"
    assert all(e.mode is m.ExecutionMode.FAKE for e in events)
    order = kinds(events)
    assert order.index("decision.ready") < order.index("cleanup.completed")
    found = [e for e in events if e.type is m.EventType.COUNTEREXAMPLE_DISCOVERED]
    assert [(e.candidate_id, e.data["case_id"]) for e in found] == [
        ("in-process-mutex", "many-workers")
    ]
    moves = [e.data["to"] for e in events if e.type is m.EventType.EXPERIMENT_STATE]
    assert moves == [
        "approval_required",
        "approved",
        "preparing",
        "checkpointed",
        "running",
        "evaluating",
        "deciding",
        "completed",
    ]


async def test_who_runs_which_cases(tmp_path: Path) -> None:
    lab = Lab(tmp_path)
    await lab.finished()
    ran: dict[str, list[str]] = {}
    for candidate, name in lab.evaluator.log:
        ran.setdefault(candidate, []).append(name)
    everything = ["flash-sale", "retry", "many-workers", "held-flash"]
    assert ran["control"] == everything
    assert ran["conditional-stock-update"] == everything
    assert ran["in-process-mutex"] == everything[:3]
    names = [name for _, name in lab.evaluator.sandboxes]
    assert len(set(names)) == len(names), "an evaluation fork was used twice"
    assert not any("-cand-" in name for name in names), "a candidate sandbox was evaluated"


async def test_a_candidate_that_fails_fixed_cases_still_meets_the_counterexample(
    tmp_path: Path,
) -> None:
    lab = Lab(tmp_path, agent=FakeAgent(writes("# nothing useful\n"), writes("# atomic\n")))
    await lab.finished()
    assert ("conditional-stock-update", "many-workers") in lab.evaluator.log
    assert ("conditional-stock-update", "held-flash") not in lab.evaluator.log


async def test_heldout_failure_disqualifies(tmp_path: Path) -> None:
    lab = Lab(tmp_path, agent=FakeAgent(writes("# overfit\n"), writes("# overfit \n")))
    view = await lab.finished()
    assert view.decision is not None
    assert view.decision.outcome is m.DecisionOutcome.NO_WINNER
    assert view.state is S.COMPLETED


async def test_new_files_and_commits_reach_the_patch_and_byproducts_do_not(tmp_path: Path) -> None:
    async def act(root: Path) -> None:
        import subprocess

        (root / APP / "stock.py").write_text("# atomic\n")
        for args in (
            ["add", "-A"],
            ["-c", "user.name=a", "-c", "user.email=a@a", "commit", "-qm", "x"],
        ):
            subprocess.run(["git", *args], cwd=root, check=True)  # noqa: S603, S607, ASYNC221
        (root / APP / "main.py").write_text("import stock\n")
        (root / APP / "__pycache__").mkdir()
        (root / APP / "__pycache__" / "main.pyc").write_bytes(b"\0\1")
        (root / "demo/lastdrop/shop.db").write_bytes(b"\0")
        (root / "demo/lastdrop/.venv").mkdir()
        (root / "demo/lastdrop/.venv/x.py").write_text("x")

    lab = Lab(tmp_path, agent=FakeAgent(act, writes("# mutex\n")))
    view = await lab.finished()
    patch = next(p for p in view.patches if p.candidate_id == "conditional-stock-update")
    assert patch.changed_paths == [f"{APP}/main.py", f"{APP}/stock.py"]
    assert (patch.lines_added, patch.lines_removed, patch.has_binary) == (2, 2, False)
    assert patch.origin == "test_only"
    assert view.decision and view.decision.recommended_patch_id == patch.patch_id


async def test_forbidden_change_is_refused_and_never_evaluated(tmp_path: Path) -> None:
    bad = writes("CHEAT = 1\n", f"{APP}/authoriser_client.py")
    lab = Lab(tmp_path, agent=FakeAgent(bad, writes("# atomic\n")))
    view = await lab.finished()
    refused = next(p for p in view.patches if p.candidate_id == "conditional-stock-update")
    assert refused.validation is not None and not refused.validation.accepted
    assert "conditional-stock-update" not in {name for name, _ in lab.evaluator.log}
    assert states(view)["candidate", "conditional-stock-update"] == "rejected"
    assert view.decision and view.decision.recommended_candidate == "in-process-mutex"
    assert any(a.filename == "conditional-stock-update.patch" for a in view.artifacts)


async def test_empty_and_oversized_changes(tmp_path: Path) -> None:
    async def nothing(root: Path) -> None:
        pass

    config = EngineConfig(retry_base_s=0.001, max_patch_bytes=2_000)
    lab = Lab(tmp_path, agent=FakeAgent(nothing, writes("# x\n" * 5_000)), config=config)
    view = await lab.finished()
    errors = {t.candidate_id: t.error for t in view.timelines if t.role == "candidate"}
    assert errors["conditional-stock-update"] == "the coding agent left no change"
    assert "larger than 2000 bytes" in (errors["in-process-mutex"] or "")
    assert view.state is S.COMPLETED
    assert view.decision and view.decision.outcome is m.DecisionOutcome.NO_WINNER
    assert {name for name, _ in lab.evaluator.log} == {"control"}


async def test_a_destroyed_repository_is_the_candidates_problem(tmp_path: Path) -> None:
    async def wreck(root: Path) -> None:
        import shutil

        shutil.rmtree(root / ".git")

    lab = Lab(tmp_path, agent=FakeAgent(wreck, writes("# atomic\n")))
    view = await lab.finished()
    assert states(view)["candidate", "conditional-stock-update"] == "rejected"
    assert view.decision and view.decision.recommended_candidate == "in-process-mutex"


async def test_failed_agent_keeps_its_partial_patch(tmp_path: Path) -> None:
    lab = Lab(tmp_path)
    lab.agent.exit_code = 1
    view = await lab.finished()
    assert view.state is S.COMPLETED
    assert view.decision and view.decision.outcome is m.DecisionOutcome.NO_WINNER
    assert len(view.patches) == 2
    assert all(p.validation and not p.validation.accepted for p in view.patches)
    assert len(view.agent_runs) == 2


async def test_agent_timeout_stops_the_worker(tmp_path: Path) -> None:
    stopped = []

    async def forever(root: Path) -> None:
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            stopped.append(root.name)
            raise

    config = EngineConfig(retry_base_s=0.001, worker_cap_s=0.1)
    lab = Lab(tmp_path, agent=FakeAgent(forever, writes("# atomic\n")), config=config)
    view = await lab.finished()
    assert len(stopped) == 1
    late = next(r for r in view.agent_runs if r.timed_out)
    assert late.exit_code is None and late.usage.cost_usd is None
    assert states(view)["candidate", "conditional-stock-update"] == "rejected"
    assert view.decision and view.decision.recommended_candidate == "in-process-mutex"


async def test_one_failed_fork_does_not_sink_the_other(tmp_path: Path) -> None:
    lab = Lab(tmp_path)
    lab.lifecycle.errors["fork:candidate"] = [CapacityExceeded("no room")]
    view = await lab.finished(max_concurrent_workers=1)
    assert states(view)["candidate", "conditional-stock-update"] == "error"
    assert view.state is S.INCONCLUSIVE, "nobody qualified and one candidate was never tested"
    assert view.decision and view.decision.outcome is m.DecisionOutcome.INCONCLUSIVE
    assert any("no room" in limit for limit in view.decision.coverage_limits)


async def test_recommendation_survives_an_untested_rival_but_says_so(tmp_path: Path) -> None:
    lab = Lab(tmp_path, agent=FakeAgent(writes("# mutex\n"), writes("# atomic\n")))
    lab.lifecycle.errors["fork:candidate"] = [CapacityExceeded("no room")]
    view = await lab.finished(max_concurrent_workers=1)
    assert view.state is S.COMPLETED
    assert view.decision and view.decision.recommended_candidate == "in-process-mutex"
    assert view.decision.coverage_limits


async def test_infrastructure_failure_for_everyone_is_inconclusive(tmp_path: Path) -> None:
    lab = Lab(tmp_path)
    lab.lifecycle.errors["fork:candidate"] = [CapacityExceeded("no room")] * 2
    view = await lab.finished()
    assert view.state is S.INCONCLUSIVE and view.decision is None
    assert "no room" in (view.error or "")
    assert lab.evaluator.log == []
    assert lab.lifecycle.live == {}


async def test_unmeasured_baseline_is_inconclusive(tmp_path: Path) -> None:
    lab = Lab(tmp_path)
    lab.lifecycle.errors["fork:control"] = [LifecycleError("control never came up")]
    view = await lab.finished()
    assert view.state is S.INCONCLUSIVE and view.decision is None
    assert "control never came up" in (view.error or "")


async def test_baseline_with_only_infrastructure_errors_is_inconclusive(tmp_path: Path) -> None:
    lab = Lab(tmp_path)
    lab.evaluator.rule = lambda source, _: m.Verdict.INFRA_ERROR
    view = await lab.finished()
    assert view.state is S.INCONCLUSIVE and view.decision is None


async def test_failed_preparation_fails_and_cleans_up(tmp_path: Path) -> None:
    lab = Lab(tmp_path)
    lab.templates.errors = [LifecycleError("build broke at /home/x with sk-" + "a" * 30)]
    view = await lab.finished()
    assert view.state is S.FAILED
    assert "build broke" in (view.error or "") and "sk-a" not in (view.error or "")
    assert lab.lifecycle.live == {}, "the half-built template was left behind"
    assert "experiment.failed" in kinds(lab.events(view.spec.experiment_id))


async def test_transient_errors_are_retried_a_bounded_number_of_times(tmp_path: Path) -> None:
    lab = Lab(tmp_path)
    lab.templates.errors = [TransientLifecycleError("again")]
    lab.lifecycle.errors["fork:candidate"] = [TransientLifecycleError("again")]
    assert (await lab.finished()).state is S.COMPLETED

    other = Lab(tmp_path / "b")
    other.lifecycle.errors["create"] = [TransientLifecycleError("still down")] * 9
    view = await other.finished()
    assert view.state is S.FAILED
    assert [c[0] for c in other.lifecycle.calls].count("create") == FAST.retry_attempts


async def test_a_fork_that_worked_but_reported_failure_is_found_again(tmp_path: Path) -> None:
    lab = Lab(tmp_path)
    lab.lifecycle.create_then_fail = True
    lab.lifecycle.errors["fork:candidate"] = [TransientLifecycleError("connection lost")]
    view = await lab.finished()
    assert view.state is S.COMPLETED
    assert lab.lifecycle.live == {}
    assert lab.lifecycle.peak <= 3


async def test_changed_template_voids_the_result(tmp_path: Path) -> None:
    lab = Lab(tmp_path)

    async def tamper(candidate: str, _: m.WorkloadCase) -> None:
        template = next(r for r in lab.lifecycle.live.values() if r.role == "template")
        (Path(template.workdir) / APP / "main.py").write_text("tampered\n")

    lab.evaluator.hook = tamper
    view = await lab.finished()
    assert view.state is S.INCONCLUSIVE and view.decision is None
    assert view.error == "the template changed during the experiment"
    facts = lab.engine.store.facts(view.spec.experiment_id)
    assert facts["template_tree_before"] != facts["template_tree_after"]


async def test_wrong_fixture_is_refused(tmp_path: Path) -> None:
    lab = Lab(tmp_path)
    lab.templates.fixture_digest = "0" * 64
    view = await lab.finished()
    assert view.state is S.FAILED and "fixture" in (view.error or "")


@pytest.mark.parametrize(
    "fields",
    [
        {"candidate_id": "someone-else"},
        {"fixture_digest": "0" * 64},
        {"mode": m.ExecutionMode.SPRITES},
        {"evaluator_version": "other"},
        {"origin": m.CaseOrigin.HELDOUT},
    ],
)
async def test_results_that_do_not_belong_here_are_not_stored(
    tmp_path: Path, fields: dict[str, Any]
) -> None:
    lab = Lab(tmp_path)
    lab.evaluator.fields = fields
    view = await lab.finished()
    assert view.state is S.INCONCLUSIVE and view.decision is None
    assert lab.engine.store.results(view.spec.experiment_id) == []


async def test_a_decision_for_an_unvalidated_patch_is_refused(tmp_path: Path) -> None:
    lab = Lab(tmp_path)
    honest = lab.evaluator.decide

    def swapped(*args: Any) -> m.Decision:
        return honest(*args).model_copy(update={"recommended_patch_id": "pat_other"})

    lab.evaluator.decide = swapped  # type: ignore[method-assign]
    view = await lab.finished()
    assert view.state is S.INCONCLUSIVE and view.decision is None


async def test_proposals_cannot_pose_as_planned_cases(tmp_path: Path) -> None:
    lab = Lab(tmp_path)
    lab.evaluator.proposals = [case("late", m.CaseOrigin.FIXED)]
    assert (await lab.finished()).state is S.INCONCLUSIVE


async def test_proposals_are_capped_and_never_replace_a_case(tmp_path: Path) -> None:
    lab = Lab(tmp_path)
    lab.evaluator.proposals = [
        case(name, m.CaseOrigin.GENERATED) for name in ("flash-sale", *"abcdefgh")
    ]
    view = await lab.finished()
    assert [c.case_id for c in view.generated_cases] == list("abcde")


async def test_wall_clock_limit(tmp_path: Path) -> None:
    config = EngineConfig(retry_base_s=0.001, wall_clock_cap_s=0.4, stop_grace_s=1)
    lab = Lab(tmp_path, config=config)
    lab.lifecycle.hang_on = "fork:control"
    view = await lab.finished()
    assert view.state is S.INCONCLUSIVE and "time limit" in (view.error or "")
    assert lab.lifecycle.live == {}
    assert view.patches, "patches collected before the limit are kept"


@pytest.mark.parametrize(
    "stage", ["create", "checkpoint", "fork:candidate", "exec", "fork:control", "fork:evaluation"]
)
async def test_cancel_at_any_stage_leaves_no_sandbox(tmp_path: Path, stage: str) -> None:
    lab = Lab(tmp_path)
    lab.lifecycle.hang_on = stage
    experiment_id = await lab.approved()
    await lab.engine.run(experiment_id, "key-00000001")
    async with asyncio.timeout(10):
        await lab.lifecycle.reached.wait()
    lab.lifecycle.hang_on = None
    view = await lab.engine.cancel(experiment_id)
    assert view.cancel_requested
    async with asyncio.timeout(5):
        await lab.engine.join(experiment_id)
    view = await lab.engine.get(experiment_id)
    assert view.state is S.CANCELLED
    assert lab.lifecycle.live == {}
    assert all(not m.CANDIDATE_TRANSITIONS[t.state] for t in view.timelines)
    assert (await lab.engine.cancel(experiment_id)).state is S.CANCELLED
    assert any(a.kind == "manifest" for a in view.artifacts)


async def test_cancel_while_the_agent_works_and_while_cases_run(tmp_path: Path) -> None:
    for where in ("agent", "case"):
        reached = asyncio.Event()

        async def block(*_: object, reached: asyncio.Event = reached) -> None:
            reached.set()
            await asyncio.Event().wait()

        lab = Lab(tmp_path / where)
        if where == "agent":
            lab.agent.behaviours = (block, block)
        else:
            lab.evaluator.hook = block
        experiment_id = await lab.approved()
        await lab.engine.run(experiment_id, "key-00000001")
        async with asyncio.timeout(10):
            await reached.wait()
        await lab.engine.cancel(experiment_id)
        async with asyncio.timeout(5):
            await lab.engine.join(experiment_id)
        assert lab.engine.store.state(experiment_id) is S.CANCELLED
        assert lab.lifecycle.live == {}


async def test_overlap_is_measured_not_assumed(tmp_path: Path) -> None:
    async def slow(root: Path) -> None:
        await asyncio.sleep(0.05)
        (root / APP / "main.py").write_text("# atomic\n")

    together = Lab(tmp_path / "a", agent=FakeAgent(slow, slow))
    view = await together.finished(max_live_sandboxes=3)
    parallel = together.engine.store.facts(view.spec.experiment_id)["parallelism"]
    assert parallel["peak_parallel_workers"] == 2 and parallel["overlap_seconds"] > 0

    serial = Lab(tmp_path / "b", agent=FakeAgent(slow, slow))
    view = await serial.finished(max_live_sandboxes=2)
    assert serial.engine.store.facts(view.spec.experiment_id)["parallelism"] == {
        "peak_parallel_workers": 1,
        "overlap_seconds": 0.0,
    }


async def test_a_sandbox_that_will_not_die_keeps_its_slot_and_is_reported(tmp_path: Path) -> None:
    lab = Lab(tmp_path)
    lab.lifecycle.errors["destroy"] = [LifecycleError("refused")] * 50
    async with asyncio.timeout(10):
        view = await lab.finished(max_live_sandboxes=2)
    assert view.state is S.INCONCLUSIVE
    assert lab.lifecycle.peak <= 2
    rows = lab.engine.store.sandboxes(view.spec.experiment_id)
    assert {r.state for r in rows} == {"orphaned"}
    cleanup = next(
        e for e in lab.events(view.spec.experiment_id) if e.type is m.EventType.CLEANUP_COMPLETED
    )
    assert len(cleanup.data["orphaned"]) == 2

    lab.lifecycle.errors["destroy"] = []
    await lab.engine.start()
    assert lab.lifecycle.live == {}


async def test_cleanup_never_touches_another_experiments_sandbox(tmp_path: Path) -> None:
    lab = Lab(tmp_path)
    (tmp_path / "boxes").mkdir()
    stranger = await lab.lifecycle.create(
        name="somebody-elses", experiment_id="exp_other", labels=[]
    )
    await lab.finished()
    assert list(lab.lifecycle.live.values()) == [stranger]


async def test_evidence_files(tmp_path: Path) -> None:
    lab = Lab(tmp_path)
    lab.agent.log = "Authorization: Bearer topsecret\nmail me@example.com"
    view = await lab.finished()
    bodies = {}
    for ref in view.artifacts:
        stored, body = await lab.engine.read_artifact(view.spec.experiment_id, ref.artifact_id)
        assert stored == ref
        bodies[ref.filename] = body
    assert set(bodies) == {
        "conditional-stock-update.patch",
        "conditional-stock-update.log",
        "in-process-mutex.patch",
        "in-process-mutex.log",
        "results.json",
        "decision.md",
        "replay.md",
        "manifest.json",
    }
    assert not any(b"topsecret" in b or b"me@example.com" in b for b in bodies.values())
    manifest = json.loads(bodies["manifest.json"])
    assert view.approval is not None
    assert manifest["approved_spec_sha256"] == view.approval.spec_sha256 == manifest["spec_sha256"]
    assert manifest["facts"]["template_tree_after"] == manifest["facts"]["template_tree_before"]
    assert set(manifest["artifacts"]) == set(bodies) - {"manifest.json"}
    assert manifest["mode"] == "fake"
    assert len(json.loads(bodies["results.json"])["results"]) == 11
    assert b"recommended" in bodies["decision.md"]


async def test_verified_failures_are_remembered_without_the_heldout_suite(tmp_path: Path) -> None:
    lab = Lab(tmp_path)
    first = await lab.finished()
    records = lab.engine.store.failures(first.spec.project_id)
    assert {(r.candidate_id, r.case_id) for r in records} == {
        ("control", "flash-sale"),
        ("control", "retry"),
        ("control", "many-workers"),
        ("in-process-mutex", "many-workers"),
    }
    assert all(r.verified for r in records)

    lab.lifecycle.errors.clear()
    second = await lab.engine.plan(
        m.PlanRequest(project_id=first.spec.project_id, goal="Concurrent buyers must not oversell")
    )
    asked = lab.model.asked[-1][1]
    assert "Failures observed in earlier experiments" in asked and "held-flash" not in asked
    assert "memory.matched" in kinds(lab.events(second.spec.experiment_id))


async def test_broken_memory_does_not_stop_an_experiment(tmp_path: Path) -> None:
    class Broken:
        async def save(self, record: m.FailureRecord) -> None:
            raise RuntimeError("down")

        async def search(self, project_id: str, text: str, limit: int = 5) -> list[Any]:
            raise RuntimeError("down")

    lab = Lab(tmp_path, memory=Broken())
    view = await lab.finished()
    assert view.state is S.COMPLETED
    facts = lab.engine.store.facts(view.spec.experiment_id)
    assert facts["failures_remembered"] == {"saved": 0, "found": 4}


async def test_an_unmeasured_candidate_is_an_error_not_an_application_failure(
    tmp_path: Path,
) -> None:
    lab = Lab(tmp_path, agent=FakeAgent(writes("# unreachable\n"), writes("# mutex\n")))
    honest = lab.evaluator.summarise

    def rule(source: str, _: m.WorkloadCase) -> m.Verdict:
        return m.Verdict.INFRA_ERROR if "unreachable" in source else m.Verdict.FAIL

    def summarise(*args: Any) -> m.CandidateSummary:
        summary = honest(*args)
        if summary.cases_other:
            summary.gate_verdict = m.Verdict.INFRA_ERROR
        return summary

    lab.evaluator.rule = rule
    lab.evaluator.summarise = summarise  # type: ignore[method-assign]
    view = await lab.finished()
    assert states(view)["evaluation", "conditional-stock-update"] == "error"
    assert states(view)["evaluation", "in-process-mutex"] == "rejected"
    results = lab.engine.store.results(view.spec.experiment_id)
    assert "infra_error" in {r.verdict.value for r in results}


async def test_results_from_another_source_tree_are_refused(tmp_path: Path) -> None:
    lab = Lab(tmp_path)
    honest = lab.evaluator.validate_patch

    def validate(*args: Any) -> m.PatchValidation:
        return honest(*args).model_copy(update={"applied_tree_sha256": "1" * 64})

    lab.evaluator.validate_patch = validate  # type: ignore[method-assign]
    assert (await lab.finished()).state is S.COMPLETED, "the fork's own digest also counts"

    other = Lab(tmp_path / "b")
    other.evaluator.validate_patch = validate  # type: ignore[method-assign]

    async def swap(candidate: str, _: m.WorkloadCase) -> None:
        other.evaluator.fields = {} if candidate == "control" else {"source_tree_sha256": "2" * 64}

    other.evaluator.hook = swap
    view = await other.finished()
    assert view.state is S.INCONCLUSIVE
    errors = {t.error for t in view.timelines if t.role == "evaluation"}
    assert errors == {"a result has the wrong source tree"}


async def test_long_errors_keep_their_beginning(tmp_path: Path) -> None:
    lab = Lab(tmp_path)
    lab.templates.errors = [LifecycleError("the build failed because " + "x" * 5_000)]
    view = await lab.finished()
    assert (view.error or "").startswith("the build failed because")


async def test_a_dropped_connection_does_not_lose_a_finished_patch(tmp_path: Path) -> None:
    lab = Lab(tmp_path)

    async def then_flaky(root: Path) -> None:
        (root / APP / "main.py").write_text("# atomic\n")
        lab.lifecycle.errors["exec"] = [TransientLifecycleError("dropped")]

    lab.agent.behaviours = (then_flaky, writes("# mutex\n"))
    view = await lab.finished(max_concurrent_workers=1)
    assert view.decision and view.decision.recommended_candidate == "conditional-stock-update"
