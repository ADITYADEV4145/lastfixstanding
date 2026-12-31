from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from ..contracts.models import (
    CaseResult,
    ExperimentView,
    MetricValue,
    WorkloadCase,
    utcnow,
)
from ..security.hashing import spec_digest


def _json(value: Any) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode()


def _one_line(text: str) -> str:
    return " ".join(text.split()).replace("|", "\\|")


def results_json(
    view: ExperimentView, cases: Sequence[WorkloadCase], results: Sequence[CaseResult]
) -> bytes:
    return _json(
        {
            "experiment_id": view.spec.experiment_id,
            "mode": view.spec.mode.value,
            "evaluator_version": view.spec.evaluator_version,
            "cases": [c.model_dump(mode="json") for c in cases],
            "results": [r.model_dump(mode="json") for r in results],
        }
    )


def manifest_json(
    view: ExperimentView,
    results: Sequence[CaseResult],
    error: str | None,
) -> bytes:
    spec = view.spec
    return _json(
        {
            "schema_version": spec.schema_version,
            "written_at": utcnow().isoformat(),
            "experiment_id": spec.experiment_id,
            "mode": spec.mode.value,
            "state_when_written": view.state.value,
            "error": error,
            "outcome": view.decision.outcome.value if view.decision else None,
            "approved_spec_sha256": view.approval.spec_sha256 if view.approval else None,
            "spec_sha256": spec_digest(spec),
            "base_commit": spec.base_commit,
            "fixture": {"id": spec.fixture_id, "sha256": spec.fixture_digest},
            "lockfile_sha256": spec.lockfile_digest,
            "evaluator_version": spec.evaluator_version,
            "heldout_suite": {
                "version": spec.heldout_suite_version,
                "sha256": spec.heldout_suite_digest,
            },
            "checkpoint_id": spec.checkpoint_id,
            "template": {
                "name": view.template.name,
                "sandbox_id": view.template.sandbox_id,
            }
            if view.template
            else None,
            "facts": view.facts,
            "memory_matches": [m.record.failure_id for m in view.memory_matches],
            "patches": {
                p.candidate_id: {
                    "patch_id": p.patch_id,
                    "sha256": p.sha256,
                    "base_commit": p.base_commit,
                    "origin": p.origin,
                    "accepted": bool(p.validation and p.validation.accepted),
                    "applied_tree_sha256": p.validation.applied_tree_sha256
                    if p.validation
                    else None,
                }
                for p in view.patches
            },
            "source_trees": {
                candidate: sorted(
                    {r.source_tree_sha256 for r in results_of if r.source_tree_sha256}
                )
                for candidate, results_of in _by_candidate(results).items()
            },
            "workload_sha256": {r.case_id: r.workload_digest for r in results},
            "sandboxes": [
                {
                    "candidate_id": t.candidate_id,
                    "role": t.role.value,
                    "name": t.sandbox_name,
                    "sandbox_id": t.sandbox_id,
                }
                for t in view.timelines
                if t.sandbox_name
            ],
            "artifacts": {a.filename: a.sha256 for a in view.artifacts},
        }
    )


def _by_candidate(results: Sequence[CaseResult]) -> dict[str, list[CaseResult]]:
    grouped: dict[str, list[CaseResult]] = {}
    for result in results:
        grouped.setdefault(result.candidate_id, []).append(result)
    return grouped


def _metric(value: MetricValue) -> str:
    if value.value is None:
        return f"{value.metric.value}: not measured"
    note = ", low confidence" if value.low_confidence else ""
    return f"{value.metric.value}: {value.value:g} {value.unit} ({value.samples} samples{note})"


def decision_markdown(view: ExperimentView, error: str | None) -> bytes:
    spec = view.spec
    lines = [
        f"# Experiment {spec.experiment_id}",
        "",
        f"Mode: `{spec.mode.value}`. Base commit: `{spec.base_commit}`.",
        "",
        "Goal, as the owner wrote it:",
        "",
        *[f"> {line}" for line in spec.goal.splitlines()],
        "",
    ]
    decision = view.decision
    if decision is None:
        lines += ["No decision was made.", "", error or "The experiment did not get that far."]
        return ("\n".join(lines) + "\n").encode()
    lines += [
        f"Outcome: **{decision.outcome.value}**",
        "",
        decision.explanation,
        "",
        "| Timeline | Qualified | Passed | Failed | Other | Measurements | Reasons |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for summary in (decision.baseline, *decision.candidates):
        lines.append(
            f"| {summary.candidate_id} | {'yes' if summary.qualified else 'no'} "
            f"| {summary.cases_passed} | {summary.cases_failed} | {summary.cases_other} "
            f"| {_one_line('; '.join(_metric(m) for m in summary.metrics)) or 'none'} "
            f"| {_one_line('; '.join(summary.rejection_reasons)) or 'none'} |"
        )
    for title, items in (
        ("Trade-offs", decision.trade_offs),
        ("What was not covered", decision.coverage_limits),
        ("Counterexample cases", decision.counterexample_case_ids),
    ):
        if items:
            lines += ["", f"{title}:", "", *[f"- {_one_line(i)}" for i in items]]
    if error:
        lines += ["", f"Note: {error}"]
    return ("\n".join(lines) + "\n").encode()


def replay_markdown(view: ExperimentView, cases: Sequence[WorkloadCase]) -> bytes:
    spec = view.spec
    accepted = [p for p in view.patches if p.validation and p.validation.accepted]
    lines = [
        f"# Replaying {spec.experiment_id}",
        "",
        "This repeats the measurement, not the model. A coding agent asked again may write a",
        "different patch, so replay uses the recorded one. Timings will differ between machines.",
        "The original checkpoint is temporary and is not needed.",
        "",
        "1. Check out the pinned source:",
        "",
        "   ```",
        f"   git checkout {spec.base_commit}",
        "   ```",
        "",
        "2. Apply one patch from this capsule at the repository root:",
        "",
        "   ```",
        *[f"   git apply --index {p.candidate_id}.patch  # sha256 {p.sha256}" for p in accepted],
        *(["   (no patch was accepted)"] if not accepted else []),
        "   ```",
        "",
        f"3. Run evaluator `{spec.evaluator_version}` against it with the cases and seeds in",
        f"   `results.json`, {spec.trials} trials each. Skip step 2 to measure the baseline.",
        "",
        f"Fixture `{spec.fixture_id}`, sha256 `{spec.fixture_digest}`.",
        f"Lockfile sha256 `{spec.lockfile_digest}`.",
        "",
        "Cases that ran: " + ", ".join(f"`{c.case_id}` ({c.origin.value})" for c in cases) + ".",
    ]
    return ("\n".join(lines) + "\n").encode()
