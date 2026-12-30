"""Builders shared by the evaluation tests. Everything here is test data."""

from __future__ import annotations

import hashlib
import shutil
import subprocess
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path

import pytest
from forkcast.contracts.models import (
    Budget,
    CaseResult,
    ExecutionMode,
    ExperimentSpec,
    HardConstraint,
    Hypothesis,
    InvariantId,
    InvariantResult,
    PatchArtifact,
    PatchValidation,
    SandboxRef,
    Verdict,
    WorkloadCase,
    utcnow,
)
from forkcast.evaluation import DirectorySource, LastDropEvaluator, PatchError, parse_patch
from forkcast.evaluation.metrics import summarise_latency

ROOT = Path(__file__).resolve().parents[2]
REFERENCE = ROOT / "tests" / "integration" / "test_lastdrop_reference"
BASE = "a" * 40
TREE = "b" * 64
MAIN = "demo/lastdrop/app/main.py"


needs_git = pytest.mark.skipif(
    not (ROOT / ".git").exists() or shutil.which("uv") is None,
    reason="builds a template from a commit, which takes a git checkout and uv",
)


def head() -> str:
    done = subprocess.run(  # noqa: S603
        ["git", "-C", str(ROOT), "rev-parse", "HEAD"],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.strip()


@lru_cache(maxsize=1)
def evaluator() -> LastDropEvaluator:
    return LastDropEvaluator(source=DirectorySource(ROOT))


def make_spec(*names: str, trials: int = 3, **changes: object) -> ExperimentSpec:
    judge = evaluator()
    version, digest = judge.heldout_digest()
    spec = ExperimentSpec(
        project_id="prj_test",
        goal="Stop the shop from overselling",
        base_commit=BASE,
        fixture_id=judge.fixture_id,
        fixture_digest=judge.fixture_digest,
        lockfile_digest="c" * 64,
        evaluator_version=judge.version,
        mode=ExecutionMode.LOCAL,
        hypotheses=[
            Hypothesis(
                candidate_id=name,
                title=name,
                approach="x",
                rationale="x",
                expected_strength="x",
                differs_by="x",
            )
            for name in names or ("one",)
        ],
        constraints=[
            HardConstraint(
                constraint_id="stock",
                description="never oversell",
                invariant=InvariantId.SALES_WITHIN_STOCK,
            )
        ],
        initial_cases=judge.initial_cases(),
        heldout_suite_version=version,
        heldout_suite_digest=digest,
        trials=trials,
        allowed_paths=["demo/lastdrop/app/**"],
        forbidden_paths=["demo/lastdrop/app/authoriser_client.py"],
        budget=Budget(max_candidates=3),
    )
    return spec.model_copy(update=changes)


def make_patch(
    body: bytes, candidate_id: str = "one", *, accepted: bool | None = None, **changes: object
) -> PatchArtifact:
    try:
        parsed = parse_patch(body)
    except PatchError:
        parsed = []
    patch = PatchArtifact(
        experiment_id="exp_test",
        candidate_id=candidate_id,
        base_commit=BASE,
        sha256=hashlib.sha256(body).hexdigest(),
        size_bytes=len(body),
        changed_paths=[c.path for c in parsed],
        lines_added=sum(c.added for c in parsed),
        lines_removed=sum(c.removed for c in parsed),
        origin="test_only",
    )
    if accepted is not None:
        patch.validation = PatchValidation(
            accepted=accepted,
            applied_tree_sha256=TREE if accepted else None,
            reasons=[] if accepted else ["refused in a test"],
        )
    return patch.model_copy(update=changes)


def make_result(
    spec: ExperimentSpec,
    candidate_id: str,
    case: WorkloadCase,
    trial: int,
    verdict: Verdict = Verdict.PASS,
    *,
    latencies: Sequence[float] = (),
    **changes: object,
) -> CaseResult:
    result = CaseResult(
        experiment_id=spec.experiment_id,
        timeline_id=f"tl_{candidate_id}",
        candidate_id=candidate_id,
        case_id=case.case_id,
        origin=case.origin,
        trial=trial,
        seed=case.seeds[0],
        verdict=verdict,
        invariants=[
            InvariantResult(invariant=i, verdict=verdict, expected="x", observed="y")
            for i in case.invariants
        ],
        requests_total=20,
        latency=summarise_latency(latencies) if latencies else None,
        duration_ms=500,
        source_tree_sha256=TREE,
        fixture_digest=spec.fixture_digest,
        workload_digest="d" * 64,
        evaluator_version=spec.evaluator_version,
        mode=ExecutionMode.LOCAL,
        started_at=utcnow(),
    )
    return result.model_copy(update=changes)


def full_run(
    spec: ExperimentSpec,
    candidate_id: str,
    *,
    ms: float = 100,
    broken: dict[str, Verdict] | None = None,
    generated: Sequence[WorkloadCase] = (),
) -> list[CaseResult]:
    """A complete set of synthetic results: every case, every trial."""
    results = []
    for case in [*spec.initial_cases, *generated, *evaluator().heldout_cases()]:
        verdict = (broken or {}).get(case.case_id, Verdict.PASS)
        samples = [ms] * 40 if case.latency_eligible else ()
        results += [
            make_result(spec, candidate_id, case, trial, verdict, latencies=samples)
            for trial in range(1, spec.trials + 1)
        ]
    return results


def local_sandbox(workdir: Path, name: str = "evaluation") -> SandboxRef:
    return SandboxRef(
        name=name,
        sandbox_id=f"local-{name}",
        mode=ExecutionMode.LOCAL,
        workdir=str(workdir),
        experiment_id="exp_test",
        role="evaluation",
    )
