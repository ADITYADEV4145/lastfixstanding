"""In-memory and temporary-folder doubles for the engine's collaborators.

Everything here reports mode `fake`. The git work is real, on small throwaway repositories, so
that patch collection and application are exercised for what they are. Nothing in this file is a
measurement of LastDrop.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import shutil
from collections import defaultdict
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from forkcast.contracts import models as m
from forkcast.contracts.interfaces import (
    AgentTask,
    ExecResult,
    LifecycleError,
    OnLog,
    OnResult,
    OwnershipViolation,
    PreparedTemplate,
    SandboxNotFound,
)
from forkcast.lifecycle.names import sandbox_name
from forkcast.orchestrator.build import build_engine
from forkcast.orchestrator.config import EngineConfig
from forkcast.orchestrator.engine import EngineParts, ForkcastEngine
from forkcast.planner.profile import TargetProfile, lastdrop_profile
from forkcast.security.hashing import canonical_json, sha256_bytes
from forkcast.workers.process import run_process

APP = "demo/lastdrop/app"
FIXTURE = "f" * 64
LOCKFILE = "e" * 64
COMMIT = "a" * 40
BASELINE = "def purchase():\n    return 'check then write'\n"
FAKE = m.ExecutionMode.FAKE


def tree_of(folder: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(folder.rglob("*")):
        if path.is_file() and ".git" not in path.relative_to(folder).parts:
            digest.update(f"{path.relative_to(folder)}\0".encode() + path.read_bytes())
    return digest.hexdigest()


class FakeLifecycle:
    mode = FAKE

    def __init__(self, root: Path) -> None:
        self.root = root
        self.live: dict[str, m.SandboxRef] = {}
        self.saved: dict[str, Path] = {}
        self.peak = 0
        self.calls: list[tuple[str, str]] = []
        self.errors: dict[str, list[Exception]] = defaultdict(list)
        self.create_then_fail = False
        self.hang_on: str | None = None
        self.reached = asyncio.Event()

    async def _step(self, operation: str, name: str) -> None:
        self.calls.append((operation, name))
        if self.hang_on == operation:
            self.reached.set()
            await asyncio.Event().wait()
        await asyncio.sleep(0)
        if self.errors[operation]:
            raise self.errors[operation].pop(0)

    def _add(self, name: str, experiment_id: str, role: str, labels: Sequence[str]) -> Any:
        ref = m.SandboxRef.model_validate(
            {
                "name": name,
                "sandbox_id": m.new_id("fakebox"),
                "mode": self.mode,
                "workdir": str(self.root / name),
                "labels": list(labels),
                "experiment_id": experiment_id,
                "role": role,
            }
        )
        self.live[name] = ref
        self.peak = max(self.peak, len(self.live))
        return ref

    def _own(self, ref: m.SandboxRef) -> None:
        held = self.live.get(ref.name)
        if held is None:
            raise SandboxNotFound(ref.name)
        if held.sandbox_id != ref.sandbox_id:
            raise OwnershipViolation(ref.name)

    async def create(self, *, name: str, experiment_id: str, labels: Sequence[str]) -> Any:
        await self._step("create", name)
        (self.root / name).mkdir(parents=True)
        return self._add(name, experiment_id, "template", labels)

    async def exec(
        self,
        ref: m.SandboxRef,
        argv: Sequence[str],
        *,
        cwd: str | None = None,
        env: Mapping[str, str] | None = None,
        stdin: bytes | None = None,
        timeout_s: float = 60,
        max_output_bytes: int = 1_000_000,
    ) -> ExecResult:
        self._own(ref)
        await self._step("exec", ref.name)
        return await run_process(
            argv,
            cwd=Path(cwd or ref.workdir),
            env=env or {},
            stdin=stdin or b"",
            timeout_s=timeout_s,
            max_output_bytes=max_output_bytes,
        )

    async def put_file(self, ref: m.SandboxRef, path: str, data: bytes, mode: int = 0o644) -> None:
        self._own(ref)
        (Path(ref.workdir) / path).write_bytes(data)

    async def get_file(self, ref: m.SandboxRef, path: str, max_bytes: int = 5_000_000) -> bytes:
        self._own(ref)
        return (Path(ref.workdir) / path).read_bytes()[:max_bytes]

    async def checkpoint(self, ref: m.SandboxRef, comment: str) -> m.CheckpointRef:
        self._own(ref)
        await self._step("checkpoint", ref.name)
        checkpoint_id = m.new_id("fakecp")
        self.saved[checkpoint_id] = self.root / checkpoint_id
        shutil.copytree(ref.workdir, self.saved[checkpoint_id])
        return m.CheckpointRef(checkpoint_id=checkpoint_id, source_sandbox=ref.name, mode=self.mode)

    async def fork(
        self,
        source: m.SandboxRef,
        checkpoint: m.CheckpointRef,
        *,
        name: str,
        role: str,
        labels: Sequence[str],
    ) -> m.SandboxRef:
        self._own(source)
        if self.create_then_fail:
            self.create_then_fail = False
            shutil.copytree(self.saved[checkpoint.checkpoint_id], self.root / name)
            self._add(name, source.experiment_id, role, labels)
        await self._step(f"fork:{role}", name)
        await self._step("fork", name)
        shutil.copytree(self.saved[checkpoint.checkpoint_id], self.root / name)
        return self._add(name, source.experiment_id, role, labels)

    async def exists(self, ref: m.SandboxRef) -> bool:
        return ref.name in self.live

    async def stop(self, ref: m.SandboxRef) -> None:
        await self._step("stop", ref.name)

    async def destroy(self, ref: m.SandboxRef) -> None:
        await self._step("destroy", ref.name)
        self._own(ref)
        del self.live[ref.name]
        shutil.rmtree(ref.workdir)

    async def list_owned(self, experiment_id: str) -> list[m.SandboxRef]:
        return [r for r in self.live.values() if r.experiment_id == experiment_id]


class FakeTemplates:
    def __init__(self, lifecycle: FakeLifecycle) -> None:
        self.lifecycle = lifecycle
        self.fixture_digest = FIXTURE
        self.errors: list[Exception] = []

    async def prepare(self, spec: m.ExperimentSpec) -> PreparedTemplate:
        name = sandbox_name("template", spec.experiment_id)
        box = await self.lifecycle.create(
            name=name, experiment_id=spec.experiment_id, labels=["forkcast-template"]
        )
        if self.errors:
            raise self.errors.pop(0)
        root = Path(box.workdir)
        (root / APP).mkdir(parents=True)
        (root / APP / "main.py").write_text(BASELINE)
        (root / APP / "authoriser_client.py").write_text("AUTHORISER = True\n")
        for args in (
            ["init", "-q"],
            ["add", "-A"],
            ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base"],
        ):
            done = await self.lifecycle.exec(box, ["git", *args])
            if done.exit_code != 0:
                raise LifecycleError(done.stderr.decode())
        saved = await self.lifecycle.checkpoint(box, "clean")
        checkpoint = saved.model_copy(update={"tree_sha256": tree_of(root)})
        return PreparedTemplate(box, checkpoint, tree_of(root), self.fixture_digest)

    async def tree_digest(self, ref: m.SandboxRef) -> str:
        return tree_of(Path(ref.workdir))


INVARIANT = m.InvariantId.SALES_WITHIN_STOCK


def case(case_id: str, origin: m.CaseOrigin, **params: Any) -> m.WorkloadCase:
    return m.WorkloadCase(
        case_id=case_id,
        title=f"Concurrent buyers, {case_id}",
        origin=origin,
        params=m.ScenarioParams(**params),
        seeds=[1],
        invariants=[INVARIANT],
    )


Rule = Callable[[str, m.WorkloadCase], m.Verdict]


def by_marker(source: str, scenario: m.WorkloadCase) -> m.Verdict:
    """`mutex` breaks with several processes and `overfit` breaks on held-out cases."""
    if "atomic" in source:
        return m.Verdict.PASS
    if "mutex" in source and scenario.params.server_workers == 1:
        return m.Verdict.PASS
    if "overfit" in source and scenario.origin is not m.CaseOrigin.HELDOUT:
        return m.Verdict.PASS
    return m.Verdict.FAIL


class FakeEvaluator:
    version = "fake-evaluator-1"

    def __init__(self) -> None:
        self.rule: Rule = by_marker
        self.proposals = [case("many-workers", m.CaseOrigin.GENERATED, server_workers=2)]
        self.log: list[tuple[str, str]] = []
        self.sandboxes: list[tuple[str, str]] = []
        self.hook: Callable[[str, m.WorkloadCase], Awaitable[None]] | None = None
        self.refuse: str | None = None
        self.memory_seen: list[m.FailureMatch] = []
        self.fields: dict[str, Any] = {}

    def initial_cases(self) -> list[m.WorkloadCase]:
        return [case("flash-sale", m.CaseOrigin.FIXED), case("retry", m.CaseOrigin.FIXED)]

    def heldout_cases(self) -> list[m.WorkloadCase]:
        return [case("held-flash", m.CaseOrigin.HELDOUT, buyers=31)]

    def heldout_digest(self) -> tuple[str, str]:
        raw = [c.model_dump(mode="json") for c in self.heldout_cases()]
        return "heldout-fake-1", sha256_bytes(canonical_json(raw))

    def validate_patch(
        self, patch: m.PatchArtifact, body: bytes, spec: m.ExperimentSpec
    ) -> m.PatchValidation:
        reasons = [self.refuse] if self.refuse else []
        assert patch.sha256 == sha256_bytes(body)
        reasons += [
            f"{p} is outside the approved paths"
            for p in patch.changed_paths
            if not p.startswith(APP) or p in spec.forbidden_paths
        ]
        return m.PatchValidation(accepted=not reasons, reasons=reasons)

    async def evaluate(
        self,
        *,
        spec: m.ExperimentSpec,
        timeline_id: str,
        candidate_id: str,
        sandbox: m.SandboxRef,
        cases: Sequence[m.WorkloadCase],
        on_result: OnResult,
    ) -> list[m.CaseResult]:
        self.sandboxes.append((candidate_id, sandbox.name))
        folder = Path(sandbox.workdir) / APP
        source = "\n".join(p.read_text() for p in sorted(folder.glob("*.py")))
        out = []
        for item in cases:
            self.log.append((candidate_id, item.case_id))
            if self.hook:
                await self.hook(candidate_id, item)
            verdict = self.rule(source, item)
            values: dict[str, Any] = {
                "experiment_id": spec.experiment_id,
                "timeline_id": timeline_id,
                "candidate_id": candidate_id,
                "case_id": item.case_id,
                "origin": item.origin,
                "trial": 1,
                "seed": 1,
                "verdict": verdict,
                "invariants": [
                    m.InvariantResult(
                        invariant=INVARIANT,
                        verdict=verdict,
                        expected="at most 1 sold",
                        observed="fake: 1 sold" if verdict == "pass" else "fake: 2 sold",
                    )
                ],
                "requests_total": item.params.buyers,
                "duration_ms": 1.0,
                "source_tree_sha256": tree_of(Path(sandbox.workdir)),
                "fixture_digest": FIXTURE,
                "workload_digest": sha256_bytes(item.model_dump_json().encode()),
                "evaluator_version": self.version,
                "mode": self.mode_of(sandbox),
                "started_at": m.utcnow(),
            }
            result = m.CaseResult(**{**values, **self.fields})
            await on_result(result)
            out.append(result)
        return out

    @staticmethod
    def mode_of(sandbox: m.SandboxRef) -> m.ExecutionMode:
        return sandbox.mode

    def propose_counterexamples(
        self,
        spec: m.ExperimentSpec,
        results: Sequence[m.CaseResult],
        memory: Sequence[m.FailureMatch],
    ) -> list[m.WorkloadCase]:
        self.memory_seen = list(memory)
        return self.proposals

    def summarise(
        self,
        spec: m.ExperimentSpec,
        candidate_id: str,
        results: Sequence[m.CaseResult],
        patch: m.PatchArtifact | None,
    ) -> m.CandidateSummary:
        mine = [r for r in results if r.candidate_id == candidate_id]
        failed = [r for r in mine if r.verdict is m.Verdict.FAIL]
        other = [r for r in mine if r.verdict not in (m.Verdict.PASS, m.Verdict.FAIL)]
        usable = candidate_id == "control" or bool(
            patch and patch.validation and patch.validation.accepted
        )
        ok = bool(mine) and usable and not failed and not other
        return m.CandidateSummary(
            candidate_id=candidate_id,
            qualified=ok,
            gate_verdict=m.Verdict.PASS if ok else m.Verdict.FAIL,
            rejection_reasons=[f"failed {r.case_id}" for r in failed]
            or ([] if ok else ["not measured"]),
            cases_passed=len(mine) - len(failed) - len(other),
            cases_failed=len(failed),
            cases_other=len(other),
            patch_id=patch.patch_id if patch else None,
        )

    def decide(
        self,
        spec: m.ExperimentSpec,
        results: Sequence[m.CaseResult],
        patches: Mapping[str, m.PatchArtifact],
        generated: Sequence[m.WorkloadCase],
    ) -> m.Decision:
        names = [h.candidate_id for h in spec.hypotheses]
        rows = [self.summarise(spec, n, results, patches.get(n)) for n in names]
        good = [r for r in rows if r.qualified]
        outcome = (
            m.DecisionOutcome.NO_WINNER
            if not good
            else m.DecisionOutcome.RECOMMENDED
            if len(good) == 1
            else m.DecisionOutcome.TIE
        )
        winner = good[0] if len(good) == 1 else None
        return m.Decision(
            experiment_id=spec.experiment_id,
            outcome=outcome,
            recommended_candidate=winner.candidate_id if winner else None,
            recommended_patch_id=winner.patch_id if winner else None,
            tied_candidates=[g.candidate_id for g in good] if len(good) > 1 else [],
            baseline=self.summarise(spec, "control", results, None),
            candidates=rows,
            explanation=f"fake decision: {outcome.value}",
            mode=spec.mode,
        )


Behaviour = Callable[[Path], Awaitable[None]]


def writes(text: str, path: str = f"{APP}/main.py") -> Behaviour:
    async def act(root: Path) -> None:
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)

    return act


class FakeAgent:
    adapter = "fake"
    metered = False

    def __init__(self, *behaviours: Behaviour) -> None:
        self.behaviours = behaviours or (writes("# atomic\n"), writes("# mutex\n"))
        self.tasks: list[AgentTask] = []
        self.exit_code: int | None = 0
        self.log = "fake agent log"

    async def implement(self, sandbox: m.SandboxRef, task: AgentTask, on_log: OnLog) -> m.AgentRun:
        self.tasks.append(task)
        position = [h.candidate_id for h in task.spec.hypotheses].index(
            task.hypothesis.candidate_id
        )
        await on_log("fake agent started")
        await self.behaviours[position](Path(sandbox.workdir))
        return m.AgentRun(
            experiment_id=task.spec.experiment_id,
            candidate_id=task.hypothesis.candidate_id,
            adapter="fake",
            exit_code=self.exit_code,
            duration_seconds=0.0,
            notes="I promise every test passes.",
            log_tail=self.log,
        )


IDEAS = (
    {
        "title": "Conditional stock update",
        "approach": "Decrement stock in a single SQL statement guarded by a quantity predicate.",
        "rationale": "The database serialises writers, so the check cannot go stale.",
        "expected_strength": "Correct with several processes.",
        "risks": ["Needs a compensation step when the charge fails."],
        "differs_by": "Relies on one guarded statement and holds no lock.",
    },
    {
        "title": "In-process mutex",
        "approach": "Serialise checkout handlers with an asyncio lock held around authorisation.",
        "rationale": "Only one handler can be between the check and the write.",
        "expected_strength": "Small change with little code.",
        "risks": ["Does not cover other worker processes."],
        "differs_by": "Coordinates in memory and leaves the queries alone.",
    },
    {
        "title": "Reservation ledger",
        "approach": "Insert expiring reservation rows before charging, then confirm or free them.",
        "rationale": "Unfinished purchases stay visible after a crash.",
        "expected_strength": "Recovers from restarts.",
        "risks": ["Adds a table and a recovery path."],
        "differs_by": "Persists intent separately from the final sale.",
    },
)


def plan_json(*picks: int, **extra: Any) -> str:
    return json.dumps({"hypotheses": [IDEAS[i] for i in picks or (0, 1)], **extra})


class FakePlanModel:
    model_id: str | None = "fake-planner"
    metered = False

    def __init__(self, *answers: str) -> None:
        self.answers = list(answers)
        self.asked: list[tuple[str, str]] = []

    async def complete(self, system: str, prompt: str, timeout_s: float) -> str:
        self.asked.append((system, prompt))
        return self.answers.pop(0) if self.answers else plan_json()


class FakeIssues:
    def __init__(self, title: str = "Oversold", body: str = "Two buyers got the last one.") -> None:
        self.title, self.body = title, body
        self.repo: str | None = None
        self.calls = 0

    async def fetch_issue(self, owner: str, repo: str, number: int) -> m.IssueRef:
        self.calls += 1
        return m.IssueRef(
            repo_owner=owner,
            repo_name=self.repo or repo,
            number=number,
            title=self.title,
            body=self.body,
            html_url=f"https://github.com/{owner}/{repo}/issues/{number}",
            source="local_fixture",
        )


FAST = EngineConfig(retry_base_s=0.001, stop_grace_s=2, lifecycle_timeout_s=10)


class Lab:
    """An engine over fakes, with its parts in reach."""

    def __init__(self, root: Path, **parts: Any) -> None:
        self.data = root / "data"
        self.lifecycle = parts.pop("lifecycle", None) or FakeLifecycle(root / "boxes")
        self.templates = parts.pop("templates", None) or FakeTemplates(self.lifecycle)
        self.evaluator = parts.pop("evaluator", None) or FakeEvaluator()
        self.agent = parts.pop("agent", None) or FakeAgent()
        self.model = parts.pop("plan_model", None) or FakePlanModel()
        self.issues = parts.pop("issues", None) or FakeIssues()
        self.config = parts.pop("config", FAST)
        self.more = parts
        self.engine = self.build()

    def build(self) -> ForkcastEngine:
        return build_engine(
            self.data,
            EngineParts(
                lifecycle=self.lifecycle,
                templates=self.templates,
                evaluator=self.evaluator,
                profile=profile(),
                plan_model=self.model,
                agent=self.agent,
                issues=self.issues,
                config=self.config,
                **self.more,
            ),
        )

    async def restart(self) -> ForkcastEngine:
        """What a new process would see after this one died without a chance to clean up."""
        for _, task in list(self.engine._runs.values()):
            task.cancel()
        others = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
        for task in others:
            task.cancel()
        await asyncio.gather(*others, return_exceptions=True)
        self.engine.store.close()
        self.lifecycle.hang_on = None
        self.engine = self.build()
        await self.engine.start()
        return self.engine

    async def planned(self, **budget: Any) -> m.ExperimentView:
        await self.engine.start()
        project = await self.engine.create_project(
            "owner",
            m.ProjectCreate(repo_owner="acme", repo_name="lastdrop", allowed_revision=COMMIT),
        )
        return await self.engine.plan(
            m.PlanRequest(
                project_id=project.project_id,
                goal="Stop selling the last item twice",
                budget=m.Budget(**budget),
            )
        )

    async def approved(self, **budget: Any) -> str:
        from forkcast.security.hashing import spec_digest

        view = await self.planned(**budget)
        await self.engine.approve(view.spec.experiment_id, "owner", spec_digest(view.spec))
        return view.spec.experiment_id

    async def finished(self, **budget: Any) -> m.ExperimentView:
        experiment_id = await self.approved(**budget)
        await self.engine.run(experiment_id, "key-00000001")
        async with asyncio.timeout(20):
            await self.engine.join(experiment_id)
        return self.engine.store.view(experiment_id)

    def events(self, experiment_id: str) -> list[m.Event]:
        return self.engine.store.events_after(experiment_id, 0, 10_000)


def profile() -> TargetProfile:
    return lastdrop_profile(fixture_digest=FIXTURE, lockfile_digest=LOCKFILE, trials=1)


def test_the_doubles_say_that_they_are_fake(tmp_path: Path) -> None:
    assert FakeLifecycle(tmp_path).mode is FAKE
    assert FakeAgent.adapter == "fake"
    assert "fake" in FakeEvaluator.version
