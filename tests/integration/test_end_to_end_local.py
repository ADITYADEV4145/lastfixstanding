"""A whole experiment on this machine with every real part except the models.

The plan and the "coding agent" are test doubles. The agent applies the test-only reference
patches, reports adapter `fake`, and its patches are marked `test_only`. The template, the forks,
the shop, the workloads and the measurements are real, in mode `local`, with one trial per case.
"""

# ruff: noqa: ASYNC110
from __future__ import annotations

import asyncio
import json
import os
import tempfile
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

import pytest
from forkcast.contracts import models as m
from forkcast.contracts.interfaces import AgentTask, OnLog
from forkcast.lifecycle import (
    LocalLifecycle,
    local_evaluator,
    local_templates,
    lockfile_digest,
)
from forkcast.orchestrator.build import build_engine
from forkcast.orchestrator.engine import EngineParts, ForkcastEngine
from forkcast.planner.profile import lastdrop_profile
from forkcast.security.hashing import sha256_bytes, spec_digest

from tests.unit.test_eval_support import REFERENCE, ROOT, head, needs_git
from tests.unit.test_orchestrator_support import FakePlanModel

pytestmark = needs_git

DECREMENT, LOCK = "atomic-decrement", "process-local-lock"
VOID, LEASE = "void-on-conflict", "leased-reservation"
APPROACHES = {
    DECREMENT: "Take the stock in one guarded UPDATE and hand it back after a refusal.",
    LOCK: "Hold a threading lock around the whole checkout handler.",
    VOID: "Authorise first, then write, and release the charge whenever the write loses.",
    LEASE: "Insert a reservation row that expires, charge, then confirm or free the row.",
}


def plan_for(*patches: str) -> str:
    """A planner's answer whose candidates are called like the patches that will be applied."""
    return json.dumps(
        {
            "hypotheses": [
                {
                    "title": name.replace("-", " ").capitalize(),
                    "approach": APPROACHES[name],
                    "rationale": "Known from the reference patches.",
                    "expected_strength": "Not judged here.",
                    "risks": ["Unknown."],
                    "differs_by": "Works in another place.",
                }
                for name in patches
            ]
        }
    )


class ScriptedAgent:
    """Applies a patch somebody wrote earlier. No model takes part."""

    adapter = "fake"
    metered = False

    def __init__(self, lifecycle: LocalLifecycle) -> None:
        self._lifecycle = lifecycle

    async def implement(self, sandbox: m.SandboxRef, task: AgentTask, on_log: OnLog) -> m.AgentRun:
        name = task.hypothesis.candidate_id
        await on_log(f"applying the reference patch {name}")
        done = await self._lifecycle.exec(
            sandbox, ["git", "apply", "-"], stdin=(REFERENCE / f"{name}.patch").read_bytes()
        )
        return m.AgentRun(
            experiment_id=task.spec.experiment_id,
            candidate_id=task.hypothesis.candidate_id,
            adapter="fake",
            exit_code=done.exit_code,
            duration_seconds=0.0,
            notes="A test double applied a reference patch.",
        )


@dataclass(frozen=True)
class Running:
    engine: ForkcastEngine
    lifecycle: LocalLifecycle
    experiment_id: str


@asynccontextmanager
async def started(root: Path, *patches: str) -> AsyncIterator[Running]:
    lifecycle = LocalLifecycle(root / "boxes")
    evaluator = local_evaluator(ROOT, lanes=3)
    commit = head()
    engine = build_engine(
        root / "data",
        EngineParts(
            lifecycle=lifecycle,
            templates=local_templates(lifecycle, ROOT),
            evaluator=evaluator,
            profile=lastdrop_profile(
                fixture_digest=evaluator.fixture_digest,
                lockfile_digest=lockfile_digest(ROOT, commit),
                trials=1,
            ),
            plan_model=FakePlanModel(plan_for(*patches)),
            agent=ScriptedAgent(lifecycle),
        ),
    )
    try:
        await engine.start()
        project = await engine.create_project(
            "owner",
            m.ProjectCreate(repo_owner="acme", repo_name="lastdrop", allowed_revision=commit),
        )
        plan = await engine.plan(
            m.PlanRequest(
                project_id=project.project_id,
                goal="Stop selling the last item twice",
                budget=m.Budget(max_candidates=len(patches), max_live_sandboxes=len(patches) + 2),
            )
        )
        experiment_id = plan.spec.experiment_id
        await engine.approve(experiment_id, "owner", spec_digest(plan.spec))
        await engine.run(experiment_id, "end-to-end-1")
        yield Running(engine, lifecycle, experiment_id)
    finally:
        await engine.close()
        await evaluator.close()


def processes_under(root: Path) -> list[str]:
    found = []
    for entry in Path("/proc").iterdir():
        if entry.name.isdigit():
            try:
                if os.readlink(entry / "cwd").startswith(str(root)):
                    found.append((entry / "cmdline").read_bytes().replace(b"\0", b" ").decode())
            except OSError:
                continue
    return found


def left_on_disk(root: Path) -> list[str]:
    boxes = root / "boxes"
    folders = [*(boxes / "sandboxes").iterdir(), *(boxes / "checkpoints").iterdir()]
    return [p.name for p in [*folders, *(root / "tmp").iterdir()]]


@dataclass(frozen=True)
class Finished:
    root: Path
    view: m.ExperimentView
    results: list[m.CaseResult]
    events: list[m.Event]
    files: dict[str, bytes]
    report: m.DemoReport
    seconds: float

    def verdicts(self, candidate: str) -> dict[str, m.Verdict]:
        return {r.case_id: r.verdict for r in self.results if r.candidate_id == candidate}

    def broken(self, candidate: str, case_id: str) -> set[m.InvariantId]:
        return {
            i.invariant
            for r in self.results
            if (r.candidate_id, r.case_id) == (candidate, case_id)
            for i in r.invariants
            if i.verdict is m.Verdict.FAIL
        }


async def finish(root: Path, *patches: str) -> Finished:
    began = time.monotonic()
    async with started(root, *patches) as run:
        await run.engine.join(run.experiment_id)
        view = await run.engine.get(run.experiment_id)
        assert view.state is m.ExperimentState.COMPLETED, view.error
        assert await run.lifecycle.list_owned(run.experiment_id) == []
        files = {}
        for ref in view.artifacts:
            _, files[ref.filename] = await run.engine.read_artifact(
                run.experiment_id, ref.artifact_id
            )
        return Finished(
            root=root,
            view=view,
            results=run.engine.store.results(run.experiment_id),
            events=run.engine.store.events_after(run.experiment_id, 0, 10_000),
            files=files,
            report=await run.engine.demo_report(run.experiment_id, head()),
            seconds=time.monotonic() - began,
        )


@pytest.fixture(scope="module")
def scratch(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    """Also catches what the evaluator puts into the temporary folder."""
    root = tmp_path_factory.mktemp("end-to-end")
    (root / "tmp").mkdir()
    before, tempfile.tempdir = tempfile.tempdir, str(root / "tmp")
    yield root
    tempfile.tempdir = before


@pytest.fixture(scope="module")
def done(scratch: Path) -> Finished:
    return asyncio.run(finish(scratch, DECREMENT, LOCK, LEASE))


def test_the_baseline_shows_each_of_its_defects(done: Finished) -> None:
    for case_id in ("flash-sale", "flash-sale-two-workers", "steady-sale"):
        assert m.InvariantId.SALES_WITHIN_STOCK in done.broken("control", case_id)
    for case_id in ("double-click", "retry-after-timeout"):
        assert m.InvariantId.IDEMPOTENT_REQUESTS in done.broken("control", case_id)
    for case_id in ("declined-then-next-buyer", "authoriser-outage"):
        assert done.verdicts("control")[case_id] is m.Verdict.PASS


def test_the_counterexample_beats_the_fix_that_passed_every_fixed_case(done: Finished) -> None:
    fixed = {c.case_id for c in done.view.spec.initial_cases}
    verdicts = done.verdicts(DECREMENT)
    assert {verdicts[c] for c in fixed} == {m.Verdict.PASS}
    found = [e.data for e in done.events if e.type is m.EventType.COUNTEREXAMPLE_DISCOVERED]
    assert found and all(DECREMENT in f["candidate_ids"] for f in found)
    crashes = {c.case_id for c in done.view.generated_cases if c.params.restart_during_auth}
    assert {f["case_id"] for f in found if f["candidate_ids"] == [DECREMENT]} <= crashes
    broken = set().union(*(done.broken(DECREMENT, case_id) for case_id in crashes))
    assert broken == {m.InvariantId.STOCK_RECONCILES}
    assert done.view.decision and done.view.decision.counterexample_found


def test_a_lock_in_one_process_is_rejected(done: Finished) -> None:
    verdicts = done.verdicts(LOCK)
    assert verdicts["flash-sale"] is m.Verdict.PASS
    assert verdicts["flash-sale-two-workers"] is m.Verdict.FAIL
    assert not any(c.startswith("heldout") for c in verdicts), "it was out before the last suite"


def test_the_decision_is_the_lease_and_the_control_is_only_measured(done: Finished) -> None:
    decision = done.view.decision
    assert decision is not None
    good = {c.candidate_id for c in decision.candidates if c.qualified}
    assert good == {LEASE}
    assert decision.recommended_candidate == LEASE or LEASE in decision.tied_candidates
    assert decision.heldout_confirmed
    assert set(done.verdicts(LEASE).values()) == {m.Verdict.PASS}
    states = {(t.role.value, t.candidate_id): t.state.value for t in done.view.timelines}
    assert states["control", "control"] == "measured"
    assert {n: s for (r, n), s in states.items() if r == "evaluation"} == {
        DECREMENT: "rejected",
        LOCK: "rejected",
        LEASE: "qualified",
    }
    assert "so its speed is not a target" in decision.explanation


def test_everything_says_what_it_is(done: Finished) -> None:
    assert {r.mode for r in done.results} == {e.mode for e in done.events} == {"local"}
    assert {p.origin for p in done.view.patches} == {"test_only"}
    assert {r.adapter for r in done.view.agent_runs} == {"fake"}
    assert [e.seq for e in done.events] == list(range(1, len(done.events) + 1))


def test_the_template_and_every_source_are_accounted_for(done: Finished) -> None:
    facts = done.view.facts
    clean = facts["template_tree_before"]
    assert facts["template_tree_after"] == clean
    assert done.view.checkpoint and done.view.checkpoint.tree_sha256 == clean
    trees = {
        name: {r.source_tree_sha256 for r in done.results if r.candidate_id == name}
        for name in ("control", DECREMENT, LOCK, LEASE)
    }
    assert trees["control"] == {clean}
    for patch in done.view.patches:
        assert patch.validation is not None
        assert trees[patch.candidate_id] == {patch.validation.applied_tree_sha256}
        assert (
            facts[f"evaluated_tree:{patch.candidate_id}"]["tree_sha256"]
            in trees[patch.candidate_id]
        )


def test_one_fork_serves_the_fixed_and_generated_cases_and_a_new_one_the_heldout(
    done: Finished,
) -> None:
    forks = [e.data for e in done.events if e.type is m.EventType.SPRITE_FORKED]
    count = {role: sum(f["role"] == role for f in forks) for role in ("control", "evaluation")}
    assert count == {"control": 2, "evaluation": 4}
    assert len({f["sandbox_id"] for f in forks}) == len(forks) == 9


def test_nothing_is_left(done: Finished) -> None:
    assert processes_under(done.root) == []
    assert left_on_disk(done.root) == []
    cleaned = next(e for e in done.events if e.type is m.EventType.CLEANUP_COMPLETED)
    assert cleaned.data["orphaned"] == []


def test_the_files_agree_with_their_hashes(done: Finished) -> None:
    for ref in done.view.artifacts:
        assert sha256_bytes(done.files[ref.filename]) == ref.sha256
    manifest = json.loads(done.files["manifest.json"])
    for patch in done.view.patches:
        assert sha256_bytes(done.files[f"{patch.candidate_id}.patch"]) == patch.sha256
        assert manifest["patches"][patch.candidate_id]["sha256"] == patch.sha256
        assert (
            manifest["patches"][patch.candidate_id]["applied_tree_sha256"]
            in (manifest["source_trees"][patch.candidate_id])
        )
    assert manifest["facts"]["template_tree_after"] == manifest["facts"]["template_tree_before"]
    stored = json.loads(done.files["results.json"])["results"]
    assert stored == [r.model_dump(mode="json") for r in done.results]


def test_the_public_report_holds_the_patches_and_the_raw_times(done: Finished) -> None:
    report = m.DemoReport.model_validate_json(done.report.model_dump_json())
    texts = {t.candidate_id: t.text for t in report.patch_texts}
    assert set(texts) == {DECREMENT, LOCK, LEASE}
    assert "+    while not stopped.wait(0.25):" in texts[LEASE]
    timed = [r for r in report.comparison.results if r.case_id == "steady-sale"]
    assert {len(r.latency.values_ms) for r in timed if r.latency} == {40}
    assert str(done.root) not in report.model_dump_json()
    print(f"\nthree candidates, {len(done.results)} trials in {done.seconds:.0f} s")
    assert done.view.decision
    print(done.view.decision.explanation)


async def test_no_winner_when_every_fix_is_wrong(scratch: Path) -> None:
    result = await finish(_fresh(scratch, "wrong"), LOCK, VOID)
    decision = result.view.decision
    assert decision is not None
    assert decision.outcome is m.DecisionOutcome.NO_WINNER
    assert decision.recommended_candidate is None and decision.recommended_patch_id is None
    assert not any(r.origin is m.CaseOrigin.HELDOUT for r in result.results)
    assert result.broken(VOID, "double-click") == {m.InvariantId.CHARGES_MATCH_ORDERS}
    assert left_on_disk(result.root) == [] and processes_under(result.root) == []
    print(f"\ntwo wrong candidates, {len(result.results)} trials in {result.seconds:.0f} s")


async def test_cancelling_in_the_middle_of_a_trial_leaves_nothing(scratch: Path) -> None:
    root = _fresh(scratch, "cancelled")
    async with started(root, LOCK, VOID) as run, asyncio.timeout(60):
        store = run.engine.store
        while not store.results(run.experiment_id):
            await asyncio.sleep(0.05)
        while not any("uvicorn" in p for p in processes_under(root)):
            await asyncio.sleep(0.01)
        await run.engine.cancel(run.experiment_id)
        await run.engine.join(run.experiment_id)
        view = await run.engine.get(run.experiment_id)
        assert view.state is m.ExperimentState.CANCELLED and view.decision is None
        assert await run.lifecycle.list_owned(run.experiment_id) == []
        assert processes_under(root) == []
        assert left_on_disk(root) == []
        assert {t.state for t in view.timelines} == {m.CandidateState.CANCELLED}


def _fresh(scratch: Path, name: str) -> Path:
    root = scratch / name
    (root / "tmp").mkdir(parents=True)
    tempfile.tempdir = str(root / "tmp")
    return root
