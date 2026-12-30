from __future__ import annotations

import json

import pytest
from forkcast.contracts.models import (
    CaseOrigin,
    ExecutionMode,
    FailureMatch,
    FailureRecord,
    InvariantId,
    ScenarioParams,
)
from forkcast.evaluation import HarnessTiming, parse_model_cases
from forkcast.evaluation.cases import runnable
from forkcast.evaluation.workload import build_trace

from tests.unit.test_eval_support import evaluator, make_spec


def remembered(params: ScenarioParams, *, verified: bool = True) -> FailureMatch:
    return FailureMatch(
        record=FailureRecord(
            project_id="p",
            description="stock vanished",
            architecture="fastapi and sqlite",
            scenario=params,
            case_id="old",
            result_id="res",
            experiment_id="exp_old",
            candidate_id="x",
            invariant=InvariantId.STOCK_RECONCILES,
            observed="stock 0",
            verified=verified,
            mode=ExecutionMode.LOCAL,
        ),
        score=0.8,
        match_type="structured",
        reason="same shop",
    )


def test_every_authored_case_is_runnable_and_unique() -> None:
    cases = [*evaluator().initial_cases(), *evaluator().heldout_cases()]
    assert len({c.case_id for c in cases}) == len(cases)
    for case in cases:
        assert runnable(case.params) is None, case.case_id
        assert len(case.seeds) == len(set(case.seeds)) >= 3
    fixed = {s for c in evaluator().initial_cases() for s in c.seeds}
    held = {s for c in evaluator().heldout_cases() for s in c.seeds}
    assert not fixed & held


def test_proposals_are_deterministic_bounded_and_new() -> None:
    spec = make_spec("one")
    first = evaluator().propose_counterexamples(spec, [], [])
    again = evaluator().propose_counterexamples(spec, [], [])
    assert first == again
    assert 3 <= len(first) <= 5
    known = [c.params for c in (*spec.initial_cases, *evaluator().heldout_cases())]
    for case in first:
        assert case.origin is CaseOrigin.GENERATED
        assert case.params not in known
        assert case.rationale and runnable(case.params) is None
    assert any(c.params.restart_during_auth for c in first)


def test_verified_memories_come_first_and_others_are_ignored() -> None:
    spec = make_spec("one")
    past = ScenarioParams(buyers=5, initial_stock=2, auth_decline_first=3)
    rumour = ScenarioParams(buyers=6, initial_stock=2, auth_decline_first=3)
    known = spec.initial_cases[0].params
    unfair = ScenarioParams(buyers=50, auth_latency_ms=1_000)
    memory = [remembered(rumour, verified=False), *map(remembered, (known, unfair, past, past))]
    cases = evaluator().propose_counterexamples(spec, [], memory)
    assert [c.params for c in cases if c.origin is CaseOrigin.MEMORY] == [past]
    assert cases[0].source_failure_id == memory[3].record.failure_id
    assert len(cases) <= 5


def propose(*entries: object) -> tuple[list[str], list[str]]:
    cases, refused = parse_model_cases(json.dumps(list(entries)), make_spec("one"))
    return [c.title for c in cases], refused


def test_model_proposals_are_limited_to_the_vocabulary() -> None:
    good = {"title": "Crash <b>now</b>", "params": {"buyers": 4, "restart_during_auth": True}}
    titles, refused = propose(good)
    assert titles == ["Crash b now /b"] and refused == []
    for params in (
        {"buyers": 4, "command": "rm -rf /"},
        {"buyers": 500},
        {"buyers": "4"},
        {"duplicates_per_request": 3},
        {"buyers": 50, "auth_latency_ms": 1_000},
        {"initial_stock": 0},
        "buyers=4",
        None,
    ):
        titles, refused = propose({"params": params})
        assert titles == [] and len(refused) == 1, params
    assert propose({"params": {"buyers": 4}, "shell": "x"})[0] == []
    fixed = make_spec("one").initial_cases[0].params.model_dump()
    assert propose({"params": fixed}) == ([], ["case 1: already covered"])


@pytest.mark.parametrize("text", ["", "not json", "3", '{"other": []}', "[" * 5_000, "x" * 30_000])
def test_model_nonsense_yields_no_cases(text: str) -> None:
    cases, refused = parse_model_cases(text, make_spec("one"))
    assert cases == [] and refused


def test_model_proposals_are_capped() -> None:
    many = [{"params": {"buyers": n}} for n in range(2, 12)]
    cases, refused = parse_model_cases(json.dumps(many), make_spec("one"))
    assert len(cases) == 3 and "only the first 3" in refused[-1]


def test_traces_depend_only_on_case_and_seed() -> None:
    timing = HarnessTiming()
    case = next(c for c in evaluator().initial_cases() if c.latency_eligible)
    one, same = build_trace(case, 1, timing), build_trace(case, 1, timing)
    assert one == same
    assert build_trace(case, 2, timing).digest != one.digest
    assert build_trace(case, 1, HarnessTiming(hold_limit_ms=1)).digest != one.digest
    assert len({b.request_id for b in one.buyers}) == case.params.buyers
    assert all(0 <= b.start_ms <= case.params.stagger_ms for b in one.buyers)


def test_digests_are_stable() -> None:
    judge = evaluator()
    assert judge.heldout_digest() == judge.heldout_digest()
    assert judge.heldout_digest()[1] != judge.fixture_digest
    suite = judge.initial_cases()
    assert judge.workload_digest(suite) == judge.workload_digest(judge.initial_cases())
    assert judge.workload_digest(suite) != judge.workload_digest(suite[1:])
