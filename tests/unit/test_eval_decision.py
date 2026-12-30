from __future__ import annotations

import pytest
from forkcast.contracts.models import (
    CaseResult,
    DecisionOutcome,
    ExperimentSpec,
    MetricId,
    Objective,
    PatchArtifact,
    Verdict,
)
from forkcast.evaluation.decision import BUILD_FAILURE
from forkcast.evaluation.metrics import summarise_latency

from tests.unit.test_eval_support import evaluator, full_run, make_patch, make_spec

BROKEN_BASELINE = {"flash-sale": Verdict.FAIL}


def patches(*names: str, lines: dict[str, int] | None = None) -> dict[str, PatchArtifact]:
    return {
        n: make_patch(b"", n, accepted=True, lines_added=(lines or {}).get(n, 10)) for n in names
    }


def control(spec: ExperimentSpec, **kwargs: object) -> list[CaseResult]:
    return full_run(spec, "control", broken=BROKEN_BASELINE, **kwargs)  # type: ignore[arg-type]


def test_fast_but_wrong_never_wins() -> None:
    spec = make_spec("wrong", "right")
    results = control(spec)
    results += full_run(spec, "wrong", ms=1, broken={"double-click": Verdict.FAIL})
    results += full_run(spec, "right", ms=900)
    made = evaluator().decide(spec, results, patches("wrong", "right"), [])
    assert made.outcome is DecisionOutcome.RECOMMENDED
    assert made.recommended_candidate == "right"
    assert made.heldout_confirmed
    wrong = next(c for c in made.candidates if c.candidate_id == "wrong")
    assert not wrong.qualified and "double-click" in wrong.rejection_reasons[0]


def test_one_failed_trial_is_enough_to_reject() -> None:
    spec = make_spec("one")
    results = full_run(spec, "one")
    results[4] = results[4].model_copy(update={"verdict": Verdict.FAIL})
    summary = evaluator().summarise(spec, "one", results, patches("one")["one"])
    assert (summary.qualified, summary.cases_failed) == (False, 1)
    assert "1 of 3 trials" in summary.rejection_reasons[0]


def test_no_winner_when_every_candidate_fails() -> None:
    spec = make_spec("a", "b")
    results = control(spec)
    results += full_run(spec, "a", ms=1, broken={"flash-sale": Verdict.FAIL})
    results += full_run(spec, "b", ms=2, broken={"heldout-mixed-refusals": Verdict.FAIL})
    made = evaluator().decide(spec, results, patches("a", "b"), [])
    assert made.outcome is DecisionOutcome.NO_WINNER
    assert made.recommended_candidate is None and not made.heldout_confirmed


@pytest.mark.parametrize(
    "verdict", [Verdict.UNKNOWN, Verdict.UNSUPPORTED, Verdict.INFRA_ERROR], ids=str
)
def test_unclear_results_never_pass(verdict: Verdict) -> None:
    spec = make_spec("one")
    results = control(spec) + full_run(spec, "one", broken={"double-click": verdict})
    made = evaluator().decide(spec, results, patches("one"), [])
    summary = made.candidates[0]
    assert not summary.qualified
    assert summary.gate_verdict is verdict
    assert (summary.cases_failed, summary.cases_other) == (0, 1)
    assert made.outcome is DecisionOutcome.INCONCLUSIVE


def test_an_unclear_invariant_inside_a_passing_result_does_not_pass() -> None:
    spec = make_spec("one")
    results = full_run(spec, "one")
    changed = results[0].invariants[0].model_copy(update={"verdict": Verdict.UNKNOWN})
    results[0].invariants[0] = changed
    assert not evaluator().summarise(spec, "one", results, patches("one")["one"]).qualified


def test_missing_trials_and_missing_heldout_do_not_pass() -> None:
    spec = make_spec("one")
    everything = full_run(spec, "one")
    patch = patches("one")["one"]
    short = evaluator().summarise(spec, "one", everything[1:], patch)
    assert not short.qualified and "not fully run: flash-sale" in short.rejection_reasons[0]
    fixed_only = [r for r in everything if r.origin.value == "fixed"]
    early = evaluator().summarise(spec, "one", fixed_only, patch)
    assert not early.qualified and early.gate_verdict is Verdict.UNKNOWN
    assert early.rejection_reasons == ["the held-out suite has not been run"]


def test_generated_cases_are_required_once_they_exist() -> None:
    spec = make_spec("one")
    generated = evaluator().propose_counterexamples(spec, [], [])
    results = control(spec, generated=generated) + full_run(spec, "one")
    made = evaluator().decide(spec, results, patches("one"), generated)
    assert made.outcome is DecisionOutcome.INCONCLUSIVE


def test_counterexample_is_reported_only_after_the_fixed_cases_passed() -> None:
    spec = make_spec("a", "b")
    generated = evaluator().propose_counterexamples(spec, [], [])
    bad = generated[0].case_id
    results = control(spec, generated=generated)
    results += full_run(spec, "a", generated=generated, broken={bad: Verdict.FAIL})
    results += full_run(spec, "b", generated=generated)
    made = evaluator().decide(spec, results, patches("a", "b"), generated)
    assert made.counterexample_case_ids == [bad]
    assert made.recommended_candidate == "b"

    broken = {bad: Verdict.FAIL, "flash-sale": Verdict.FAIL}
    known = control(spec, generated=generated)
    known += full_run(spec, "a", generated=generated, broken=broken)
    known += full_run(spec, "b", generated=generated)
    made = evaluator().decide(spec, known, patches("a", "b"), generated)
    assert not made.counterexample_found
    assert "No generated case broke a candidate" in made.explanation


def test_close_times_tie_and_patch_size_breaks_the_tie() -> None:
    spec = make_spec("a", "b")
    results = control(spec) + full_run(spec, "a", ms=100) + full_run(spec, "b", ms=95)
    made = evaluator().decide(spec, results, patches("a", "b", lines={"a": 5, "b": 50}), [])
    assert made.recommended_candidate == "a"
    assert "b and a differ by less than the approved 10%" in made.explanation
    assert "patch_lines, decides for a" in made.explanation

    made = evaluator().decide(spec, results, patches("a", "b"), [])
    assert made.outcome is DecisionOutcome.TIE
    assert made.recommended_candidate is None and set(made.tied_candidates) == {"a", "b"}


def by_trial(spec: ExperimentSpec, name: str, *times: float, **kwargs: object) -> list[CaseResult]:
    """Synthetic results whose steady-sale trials take these times."""
    results = full_run(spec, name, **kwargs)  # type: ignore[arg-type]
    return [
        r.model_copy(update={"latency": summarise_latency([times[r.trial - 1]] * 40)})
        if r.latency
        else r
        for r in results
    ]


def test_overlapping_trials_tie_however_far_apart_the_pooled_values_are() -> None:
    spec = make_spec("a", "b")
    results = (
        control(spec) + by_trial(spec, "a", 100, 110, 200) + by_trial(spec, "b", 190, 300, 310)
    )
    made = evaluator().decide(spec, results, patches("a", "b", lines={"a": 50, "b": 5}), [])
    pooled = {c.candidate_id: c.metrics[0].value for c in made.candidates}
    assert pooled == {"a": 200, "b": 310}
    assert made.recommended_candidate == "b"
    assert "The single trials of a and b overlap on p95_latency_ms" in made.explanation
    assert "(100 to 200 and 190 to 310 ms)" in made.explanation
    assert "patch_lines, decides for b" in made.explanation

    made = evaluator().decide(spec, results, patches("a", "b"), [])
    assert made.outcome is DecisionOutcome.TIE and set(made.tied_candidates) == {"a", "b"}
    assert "so this is a tie" in made.explanation


def test_separate_trials_and_a_gap_beyond_the_noise_floor_decide() -> None:
    spec = make_spec("a", "b")
    results = (
        control(spec) + by_trial(spec, "a", 100, 110, 120) + by_trial(spec, "b", 130, 140, 150)
    )
    made = evaluator().decide(spec, results, patches("a", "b", lines={"a": 50, "b": 5}), [])
    assert made.recommended_candidate == "a"
    assert "a is clearly ahead on p95_latency_ms" in made.explanation


@pytest.mark.parametrize("trials", [1, 2])
def test_with_fewer_than_three_trials_speed_decides_nothing(trials: int) -> None:
    spec = make_spec("a", "b", trials=trials)
    slow_and_small = full_run(spec, "a", ms=900)
    results = control(spec) + slow_and_small + full_run(spec, "b", ms=90)
    made = evaluator().decide(spec, results, patches("a", "b", lines={"a": 5, "b": 50}), [])
    assert made.recommended_candidate == "a"
    assert "Fewer than 3 trials were run" in made.explanation
    assert "ahead" not in made.explanation
    assert any("Fewer than 3 trials" in line for line in made.coverage_limits)

    sound = full_run(spec, "control", ms=900) + full_run(spec, "a", ms=90)
    alone = make_spec("a", trials=trials)
    assert evaluator().decide(alone, sound, patches("a"), []).outcome is DecisionOutcome.NO_WINNER


def test_patch_size_needs_no_trials() -> None:
    spec = make_spec("a", "b", trials=1, objective=Objective(metric="patch_lines", secondary=[]))
    results = control(spec) + full_run(spec, "a") + full_run(spec, "b")
    made = evaluator().decide(spec, results, patches("a", "b", lines={"a": 5, "b": 50}), [])
    assert made.recommended_candidate == "a"
    assert "Fewer than" not in " ".join([made.explanation, *made.coverage_limits])


def test_a_tie_is_judged_against_the_leader_only() -> None:
    spec = make_spec("a", "b", "c")
    results = control(spec) + by_trial(spec, "a", 100, 110, 150)
    results += by_trial(spec, "b", 140, 200, 230) + by_trial(spec, "c", 220, 300, 310)
    lines = {"a": 5, "b": 5, "c": 1}
    made = evaluator().decide(spec, results, patches("a", "b", "c", lines=lines), [])
    assert set(made.tied_candidates) == {"a", "b"}


def test_a_failing_baseline_is_not_a_speed_target() -> None:
    spec = make_spec("one")
    results = control(spec, ms=10) + full_run(spec, "one", ms=500)
    made = evaluator().decide(spec, results, patches("one"), [])
    assert made.recommended_candidate == "one"
    assert "so its speed is not a target" in made.explanation


def test_a_candidate_within_reach_of_a_passing_baseline_is_not_recommended() -> None:
    spec = make_spec("a", "b")
    results = by_trial(spec, "control", 100, 200, 210)
    results += by_trial(spec, "a", 60, 70, 80) + by_trial(spec, "b", 75, 76, 105)
    made = evaluator().decide(spec, results, patches("a", "b", lines={"a": 90, "b": 1}), [])
    assert made.recommended_candidate == "a", "b overlaps the baseline, so it is no improvement"
    assert "The baseline passes every case too" in made.explanation


def test_a_clear_lead_beats_patch_size() -> None:
    spec = make_spec("a", "b")
    results = control(spec) + full_run(spec, "a", ms=100) + full_run(spec, "b", ms=60)
    made = evaluator().decide(spec, results, patches("a", "b", lines={"a": 1, "b": 400}), [])
    assert made.recommended_candidate == "b"


def test_the_approved_direction_is_respected() -> None:
    objective = Objective(
        metric=MetricId.THROUGHPUT_RPS, direction="maximize", unit="requests/s", secondary=[]
    )
    spec = make_spec("a", "b", objective=objective)
    slower = [r.model_copy(update={"duration_ms": 5_000}) for r in full_run(spec, "a")]
    results = control(spec) + slower + full_run(spec, "b")
    assert evaluator().decide(spec, results, patches("a", "b"), []).recommended_candidate == "b"


def test_unmeasured_primary_metric_is_inconclusive() -> None:
    spec = make_spec("one")
    bare = [r.model_copy(update={"latency": None}) for r in full_run(spec, "one")]
    made = evaluator().decide(spec, control(spec) + bare, patches("one"), [])
    assert made.outcome is DecisionOutcome.INCONCLUSIVE


def test_correct_baseline_has_to_be_beaten_by_more_than_noise() -> None:
    spec = make_spec("one")
    for ms, outcome in ((95, DecisionOutcome.NO_WINNER), (50, DecisionOutcome.RECOMMENDED)):
        results = full_run(spec, "control", ms=100) + full_run(spec, "one", ms=ms)
        assert evaluator().decide(spec, results, patches("one"), []).outcome is outcome


def test_a_sound_baseline_and_only_wrong_fixes_is_no_winner() -> None:
    spec = make_spec("one")
    without_heldout = [r for r in full_run(spec, "control") if r.origin.value != "heldout"]
    wrong = full_run(spec, "one", broken={"double-click": Verdict.FAIL})
    made = evaluator().decide(spec, without_heldout + wrong, patches("one"), [])
    assert made.outcome is DecisionOutcome.NO_WINNER
    unclear = full_run(spec, "one", broken={"double-click": Verdict.INFRA_ERROR})
    made = evaluator().decide(spec, without_heldout + unclear, patches("one"), [])
    assert made.outcome is DecisionOutcome.INCONCLUSIVE


def test_nothing_is_decided_without_a_working_baseline() -> None:
    spec = make_spec("one")
    results = full_run(spec, "control", broken={"flash-sale": Verdict.INFRA_ERROR})
    results += full_run(spec, "one")
    made = evaluator().decide(spec, results, patches("one"), [])
    assert made.outcome is DecisionOutcome.INCONCLUSIVE
    assert evaluator().decide(spec, full_run(spec, "one"), patches("one"), []).outcome is (
        DecisionOutcome.INCONCLUSIVE
    )


def test_patch_gates() -> None:
    spec = make_spec("one")
    results = full_run(spec, "one")
    good = patches("one")["one"]
    judge = evaluator()
    assert judge.summarise(spec, "one", results, good).qualified
    assert not judge.summarise(spec, "one", results, None).qualified
    assert not judge.summarise(spec, "one", results, make_patch(b"")).qualified
    refused = judge.summarise(spec, "one", results, make_patch(b"", accepted=False))
    assert refused.gate_verdict is Verdict.FAIL
    for tree in ("e" * 64, None):
        results[0] = results[0].model_copy(update={"source_tree_sha256": tree})
        assert "not the validated patch" in str(
            judge.summarise(spec, "one", results, good).rejection_reasons
        )


def test_results_of_another_evaluator_do_not_count() -> None:
    spec = make_spec("one")
    results = full_run(spec, "one")
    results[0] = results[0].model_copy(update={"evaluator_version": "other"})
    assert not evaluator().summarise(spec, "one", results, patches("one")["one"]).qualified


def test_build_failure_is_a_failed_gate_but_not_a_failed_case() -> None:
    spec = make_spec("one")
    cases = {c.case_id: Verdict.UNKNOWN for c in spec.initial_cases}
    cases |= {c.case_id: Verdict.UNKNOWN for c in evaluator().heldout_cases()}
    results = [
        r.model_copy(update={"evidence": [f"{BUILD_FAILURE}ImportError"]})
        for r in full_run(spec, "one", broken=cases)
    ]
    made = evaluator().decide(spec, control(spec) + results, patches("one"), [])
    summary = made.candidates[0]
    assert summary.cases_failed == 0 and summary.gate_verdict is Verdict.FAIL
    assert summary.rejection_reasons == [
        "the patched application did not start, build failure: ImportError"
    ]
    assert made.outcome is DecisionOutcome.NO_WINNER


def test_percentiles_need_samples() -> None:
    few = summarise_latency([5.0] * 9)
    assert (few.p50_ms, few.p95_ms, few.max_ms, few.low_confidence) == (None, None, 5.0, True)
    some = summarise_latency([float(i) for i in range(1, 41)])
    assert (some.p50_ms, some.p95_ms, some.low_confidence) == (20.0, 38.0, True)
    assert not summarise_latency([1.0] * 100).low_confidence
    assert summarise_latency([30.004, 1.25]).values_ms == [30.0, 1.25]
