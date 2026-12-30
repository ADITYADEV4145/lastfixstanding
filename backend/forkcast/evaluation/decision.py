from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence

from ..contracts.models import (
    CandidateSummary,
    CaseResult,
    Decision,
    DecisionOutcome,
    ExperimentSpec,
    MetricId,
    MetricValue,
    PatchArtifact,
    Verdict,
    WorkloadCase,
)
from .counterexamples import discovered
from .invariants import worst
from .metrics import UNITS, measure

CONTROL = "control"
BUILD_FAILURE = "build failure: "

COVERAGE_LIMITS = [
    "The restart cases stop the application while an authorisation is still open. A crash after a "
    "charge is captured and before its order is written was not tested.",
    "One item, one database file and one machine. Nothing here speaks for several hosts.",
    "Response times come from a small shared machine and are only comparable within this run.",
]


def summarise(
    spec: ExperimentSpec,
    candidate_id: str,
    results: Sequence[CaseResult],
    patch: PatchArtifact | None,
    heldout: Sequence[WorkloadCase],
    generated: Sequence[WorkloadCase] = (),
) -> CandidateSummary:
    """Every gate has to be positively met. Anything missing or unclear leaves it unqualified."""
    own = [r for r in results if r.candidate_id == candidate_id]
    reasons: list[str] = []
    gates: list[Verdict] = []

    def gate(verdict: Verdict, reason: str) -> None:
        gates.append(verdict)
        reasons.append(reason)

    if candidate_id != CONTROL:
        _patch_gate(spec, own, patch, gate)

    required = [*spec.initial_cases, *generated, *heldout]
    known = {c.case_id for c in required}
    case_ids = [c.case_id for c in required]
    case_ids += sorted({r.case_id for r in own} - known)
    tally = {Verdict.PASS: 0, Verdict.FAIL: 0}
    missing = []
    build_failed = False
    for case_id in case_ids:
        mine = [r for r in own if r.case_id == case_id]
        verdict = worst([worst([r.verdict, *(i.verdict for i in r.invariants)]) for r in mine])
        complete = {r.trial for r in mine} >= set(range(1, spec.trials + 1))
        if not complete:
            missing.append(case_id)
            if verdict is Verdict.PASS:
                verdict = Verdict.UNKNOWN
        tally[verdict] = tally.get(verdict, 0) + 1
        if verdict is Verdict.PASS or not mine:
            continue
        build = next((e for r in mine for e in r.evidence if e.startswith(BUILD_FAILURE)), None)
        if build:
            if not build_failed:
                gate(Verdict.FAIL, f"the patched application did not start, {build[:300]}")
            build_failed = True
        elif complete or verdict is Verdict.FAIL:
            gate(verdict, _explain(case_id, mine, verdict))
    if missing:
        held = {c.case_id for c in heldout}
        if set(missing) == held:
            gate(Verdict.UNKNOWN, "the held-out suite has not been run")
        else:
            gate(Verdict.UNKNOWN, f"not fully run: {', '.join(missing)}"[:400])
    if any(
        r.evaluator_version != spec.evaluator_version or r.fixture_digest != spec.fixture_digest
        for r in own
    ):
        gate(Verdict.UNKNOWN, "some results come from a different evaluator or fixture")

    eligible = {c.case_id for c in spec.initial_cases if c.latency_eligible}
    timed = [r for r in own if r.case_id in eligible and r.verdict is not Verdict.INFRA_ERROR]
    wanted = list(dict.fromkeys([spec.objective.metric, *spec.objective.secondary]))
    passed, failed = tally[Verdict.PASS], tally[Verdict.FAIL]
    verdict = worst(gates) if gates else Verdict.PASS
    return CandidateSummary(
        candidate_id=candidate_id,
        qualified=verdict is Verdict.PASS and candidate_id != CONTROL,
        gate_verdict=verdict,
        rejection_reasons=reasons,
        metrics=[measure(metric, timed, patch) for metric in wanted],
        cases_passed=passed,
        cases_failed=failed,
        cases_other=len(case_ids) - passed - failed,
        patch_id=patch.patch_id if patch else None,
    )


def _patch_gate(
    spec: ExperimentSpec,
    own: Sequence[CaseResult],
    patch: PatchArtifact | None,
    gate: Callable[[Verdict, str], None],
) -> None:
    if patch is None:
        gate(Verdict.UNKNOWN, "there is no patch to judge")
        return
    checked = patch.validation
    if checked is None:
        gate(Verdict.UNKNOWN, "the patch was never validated")
    elif not checked.accepted:
        gate(Verdict.FAIL, f"the patch was refused: {'; '.join(checked.reasons)}"[:500])
    elif patch.base_commit != spec.base_commit:
        gate(Verdict.FAIL, "the patch was made against a different commit")
    elif any(r.source_tree_sha256 != checked.applied_tree_sha256 for r in own):
        gate(Verdict.UNKNOWN, "the evaluated source is not the validated patch")


def _explain(case_id: str, mine: Sequence[CaseResult], verdict: Verdict) -> str:
    hits: dict[str, str] = {}
    bad = 0
    for result in mine:
        broken = [i for i in result.invariants if i.verdict is verdict]
        bad += bool(broken) or result.verdict is verdict
        for item in broken:
            hits.setdefault(item.invariant.value, item.observed)
    first = next(iter(hits.items()), None)
    trials = f"{bad} of {len(mine)} trials"
    if verdict is Verdict.INFRA_ERROR:
        cause = next((r.infrastructure_error for r in mine if r.infrastructure_error), "unknown")
        return f"{case_id}: infrastructure error in {trials}, {cause}"[:500]
    if first is None:
        return f"{case_id}: {verdict.value} in {trials}"
    word = "broke" if verdict is Verdict.FAIL else f"{verdict.value} for"
    return f"{case_id}: {word} {', '.join(hits)} in {trials}. {first[0]}: {first[1]}"[:500]


def _value(summary: CandidateSummary, metric: MetricId) -> MetricValue | None:
    found = next((m for m in summary.metrics if m.metric is metric), None)
    return found if found is not None and found.value is not None else None


def _number(summary: CandidateSummary, metric: MetricId) -> float:
    found = _value(summary, metric)
    if found is None or found.value is None:
        raise ValueError(f"{summary.candidate_id} has no {metric.value}")
    return found.value


def _lower_is_better(spec: ExperimentSpec, metric: MetricId) -> bool:
    if metric is spec.objective.metric:
        return spec.objective.direction == "minimize"
    return metric is not MetricId.THROUGHPUT_RPS


def _best(
    spec: ExperimentSpec, pool: Sequence[CandidateSummary], metric: MetricId, floor_pct: float
) -> list[CandidateSummary]:
    """The leader on a metric together with everyone too close to it to tell apart."""
    lower = _lower_is_better(spec, metric)
    values = {c.candidate_id: _number(c, metric) for c in pool}
    leader = min(values.values()) if lower else max(values.values())
    margin = abs(leader) * floor_pct / 100
    return [
        c
        for c in pool
        if values[c.candidate_id] == leader or abs(values[c.candidate_id] - leader) < margin
    ]


def _show(summary: CandidateSummary, metric: MetricId) -> str:
    found = _value(summary, metric)
    if found is None:
        return f"{summary.candidate_id}: not measured"
    note = ", low confidence" if found.low_confidence else ""
    return f"{summary.candidate_id}: {found.value:g} {found.unit} (n={found.samples}{note})"


def decide(
    spec: ExperimentSpec,
    results: Sequence[CaseResult],
    patches: Mapping[str, PatchArtifact],
    generated: Sequence[WorkloadCase],
    heldout: Sequence[WorkloadCase],
) -> Decision:
    baseline = summarise(spec, CONTROL, results, None, heldout, generated)
    candidates = [
        summarise(spec, h.candidate_id, results, patches.get(h.candidate_id), heldout, generated)
        for h in spec.hypotheses
    ]
    metric = spec.objective.metric
    found = discovered(spec, results, generated)
    qualified = [c for c in candidates if c.qualified]
    limits = list(COVERAGE_LIMITS)
    trade_offs = [_show(c, m) for m in _wanted(spec) for c in qualified]

    outcome, winner, tied, why = _choose(spec, baseline, candidates, qualified)
    for case_id, names in found.items():
        broken = ", ".join(names)
        why += f" The generated case {case_id} broke {broken} after every fixed case passed."
    if generated and not found:
        why += " No generated case broke a candidate that had passed the fixed cases."
    if not generated:
        limits.append("No generated cases were run.")
    if unjudged := [c.candidate_id for c in candidates if _undecided(c)]:
        limits.append(f"Could not be fully judged: {', '.join(unjudged)}.")
    spreads = {c.candidate_id: _by_trial(spec, results, c.candidate_id) for c in qualified}
    for name, values in spreads.items():
        if len(values) > 1:
            shown = ", ".join(f"{v:g}" for v in values)
            trade_offs.append(f"{name}: {metric.value} by trial {shown} {UNITS[metric]}")
    if winner and _overlaps(spreads, winner):
        limits.append(
            f"The trials of the recommended candidate overlap another's on {metric.value}, so the "
            "order between them could change on a second run."
        )
    if any((v := _value(c, metric)) and v.low_confidence for c in qualified):
        limits.append(f"Fewer than 100 samples stand behind {metric.value}.")

    patch = patches.get(winner) if winner else None
    held_ids = {c.case_id for c in heldout}
    return Decision(
        experiment_id=spec.experiment_id,
        outcome=outcome,
        recommended_candidate=winner,
        tied_candidates=tied,
        recommended_patch_id=patch.patch_id if patch else None,
        baseline=baseline,
        candidates=candidates,
        explanation=why[:4_000],
        trade_offs=trade_offs,
        coverage_limits=limits,
        counterexample_found=bool(found),
        counterexample_case_ids=list(found),
        # Qualifying already demands every held-out trial, so this only repeats what was checked.
        heldout_confirmed=bool(qualified and held_ids),
        mode=spec.mode,
    )


def _by_trial(
    spec: ExperimentSpec, results: Sequence[CaseResult], candidate_id: str
) -> list[float]:
    metric = spec.objective.metric
    if metric is MetricId.PATCH_LINES:
        return []
    timed = {c.case_id for c in spec.initial_cases if c.latency_eligible}
    trials = [r for r in results if r.candidate_id == candidate_id and r.case_id in timed]
    values = [measure(metric, [r], None).value for r in trials]
    return [v for v in values if v is not None]


def _overlaps(spreads: Mapping[str, list[float]], winner: str) -> bool:
    own = spreads[winner]
    return bool(own) and any(
        min(values) <= max(own) and min(own) <= max(values)
        for name, values in spreads.items()
        if name != winner and values
    )


def _wanted(spec: ExperimentSpec) -> list[MetricId]:
    return list(dict.fromkeys([spec.objective.metric, *spec.objective.secondary]))


def _undecided(summary: CandidateSummary) -> bool:
    return not summary.qualified and summary.gate_verdict is not Verdict.FAIL


Choice = tuple[DecisionOutcome, str | None, list[str], str]


def _choose(
    spec: ExperimentSpec,
    baseline: CandidateSummary,
    candidates: Sequence[CandidateSummary],
    qualified: Sequence[CandidateSummary],
) -> Choice:
    metric = spec.objective.metric
    if baseline.gate_verdict not in (Verdict.PASS, Verdict.FAIL) or (
        baseline.cases_failed + baseline.cases_passed == 0
    ):
        return (
            DecisionOutcome.INCONCLUSIVE,
            None,
            [],
            "The unpatched baseline could not be evaluated in full, so there is nothing sound to "
            f"compare with. {' '.join(baseline.rejection_reasons)}"[:1_500],
        )
    if not qualified:
        unclear = [c.candidate_id for c in candidates if _undecided(c)]
        if unclear:
            text = f"No candidate qualified, and {', '.join(unclear)} could not be fully judged."
            return DecisionOutcome.INCONCLUSIVE, None, [], text
        text = "Every candidate failed at least one hard gate, so none is recommended."
        return DecisionOutcome.NO_WINNER, None, [], text

    measured = [c for c in qualified if _value(c, metric)]
    if not measured:
        text = f"Candidates qualified, but {metric.value} could not be measured for any of them."
        return DecisionOutcome.INCONCLUSIVE, None, [], text

    fixes = baseline.cases_failed > 0
    lead = _best(spec, measured, metric, spec.objective.noise_floor_pct)
    intro = (
        f"The baseline fails {baseline.cases_failed} cases. " if fixes else "The baseline passes. "
    ) + f"{len(qualified)} of {len(candidates)} candidates passed every case. "
    if not fixes and not _beats_baseline(spec, baseline, lead[0]):
        text = intro + f"None improves {metric.value} beyond the noise floor."
        return DecisionOutcome.NO_WINNER, None, [], text

    shown = "; ".join(_show(c, metric) for c in measured)
    if len(lead) == 1:
        text = f"{intro}{lead[0].candidate_id} leads on {metric.value} ({shown})."
        return DecisionOutcome.RECOMMENDED, lead[0].candidate_id, [], text

    names = [c.candidate_id for c in lead]
    intro += (
        f"On {metric.value} {', '.join(names)} are within {spec.objective.noise_floor_pct:g}%, "
        f"which counts as a tie ({shown})."
    )
    for second in spec.objective.secondary:
        if second is metric or any(_value(c, second) is None for c in lead):
            continue
        floor = 0 if second is MetricId.PATCH_LINES else spec.objective.noise_floor_pct
        lead = _best(spec, lead, second, floor)
        if len(lead) == 1:
            detail = f" {second.value} breaks it in favour of {lead[0].candidate_id}."
            return DecisionOutcome.RECOMMENDED, lead[0].candidate_id, [], intro + detail
    tied = [c.candidate_id for c in lead]
    return DecisionOutcome.TIE, None, tied, intro + " No approved secondary metric separates them."


def _beats_baseline(
    spec: ExperimentSpec, baseline: CandidateSummary, best: CandidateSummary
) -> bool:
    metric = spec.objective.metric
    if _value(baseline, metric) is None:
        return False
    before, after = _number(baseline, metric), _number(best, metric)
    gain = before - after if _lower_is_better(spec, metric) else after - before
    return gain > 0 and gain >= abs(before) * spec.objective.noise_floor_pct / 100
