from __future__ import annotations

import json
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from functools import lru_cache
from itertools import combinations, product
from typing import Any, Literal

from pydantic import ValidationError

from ..contracts.models import (
    CaseOrigin,
    CaseResult,
    ExperimentSpec,
    FailureMatch,
    ScenarioParams,
    Verdict,
    WorkloadCase,
)
from ..security.hashing import canonical_json, sha256_bytes
from .cases import ALL_INVARIANTS, runnable

MAX_PROPOSALS = 5
SEARCHED = 4
MAX_FROM_MEMORY = 2
MAX_FEATURES = 4
MAX_MODEL_TEXT = 20_000
_PLAIN = re.compile(r"[^\w .,:;()'/-]+")

_WORDS = {
    "restart": "a crash during authorisation",
    "concurrent-copies": "overlapping copies of a request",
    "sequential-copies": "repeated requests",
    "impatient": "clients that give up and retry",
    "processes": "several worker processes",
    "declines": "declined cards",
    "outage": "authoriser errors",
    "refusal-storm": "more refusals than there is stock",
    "multi-unit": "multi-unit purchases",
    "remainder": "stock that leaves a remainder",
    "scarce": "more demand than stock",
    "staggered": "arrivals spread over time",
    "slow-authoriser": "a slow authoriser",
    "crowd": "a large crowd",
}


def features(p: ScenarioParams) -> frozenset[str]:
    refusals = p.auth_decline_first + p.auth_error_first
    flags = {
        "restart": p.restart_during_auth,
        "concurrent-copies": p.duplicate_timing == "concurrent",
        "sequential-copies": p.duplicate_timing == "sequential",
        "impatient": p.duplicate_timing == "after_timeout",
        "processes": p.server_workers > 1,
        "declines": p.auth_decline_first > 0,
        "outage": p.auth_error_first > 0,
        "refusal-storm": refusals > p.initial_stock,
        "multi-unit": p.quantity > 1,
        "remainder": p.initial_stock % p.quantity > 0,
        "scarce": p.buyers * p.quantity > p.initial_stock,
        "staggered": p.arrival != "simultaneous",
        "slow-authoriser": p.auth_latency_ms >= 100,
        "crowd": p.buyers >= 20,
    }
    return frozenset(name for name, present in flags.items() if present)


Pair = tuple[str, ...]
Copies = Literal["none", "concurrent", "sequential", "after_timeout"]


def _coverage(found: frozenset[str]) -> frozenset[Pair]:
    names = sorted(found)
    return frozenset([(n,) for n in names] + list(combinations(names, 2)))


@dataclass(frozen=True, slots=True)
class _Option:
    params: ScenarioParams
    covers: frozenset[Pair]
    cost: float
    key: bytes


@lru_cache(maxsize=1)
def _search_space() -> tuple[_Option, ...]:
    options = []
    copies: tuple[tuple[int, Copies], ...] = (
        (1, "none"),
        (3, "concurrent"),
        (2, "sequential"),
        (2, "after_timeout"),
    )
    axes = product(
        (3, 6, 12),
        ((1, 1), (3, 1), (5, 2)),
        copies,
        (1, 2),
        (0, 15),
        (20, 120),
        ("none", "decline", "error"),
        (False, True),
    )
    for buyers, (stock, quantity), (n, timing), workers, gap, latency, refusal, crash in axes:
        refused = min(buyers - 1, stock + 1) if refusal != "none" else 0
        params = ScenarioParams(
            buyers=buyers,
            initial_stock=stock,
            quantity=quantity,
            duplicates_per_request=n,
            duplicate_timing=timing,
            server_workers=workers,
            arrival="staggered" if gap else "simultaneous",
            stagger_ms=gap,
            auth_latency_ms=latency,
            # Only simultaneous arrivals are held together. Staggered ones keep their own order.
            auth_hold_for=0 if gap else min(buyers * n, 12),
            auth_decline_first=refused if refusal == "decline" else 0,
            auth_error_first=refused if refusal == "error" else 0,
            restart_during_auth=crash,
        )
        if len(features(params)) <= MAX_FEATURES and runnable(params) is None:
            covers = _coverage(features(params))
            options.append(_Option(params, covers, buyers * n, canonical_json(params.model_dump())))
    return tuple(options)


def _survivor_gaps(spec: ExperimentSpec, results: Sequence[CaseResult]) -> frozenset[str]:
    """Features of cases that some candidate survived although the control did not."""
    by_case = {c.case_id: c for c in spec.initial_cases}
    failed = {(r.candidate_id, r.case_id) for r in results if r.verdict is Verdict.FAIL}
    broken = {case for who, case in failed if who == "control"}
    return frozenset(
        name
        for case_id in broken & by_case.keys()
        if any((h.candidate_id, case_id) not in failed for h in spec.hypotheses)
        for name in features(by_case[case_id].params)
    )


def _seeds(params: ScenarioParams, count: int) -> list[int]:
    base = int(sha256_bytes(canonical_json(params.model_dump()))[:8], 16)
    return [(base + 7919 * i) % 1_000_003 for i in range(count)]


def _case(
    prefix: str,
    params: ScenarioParams,
    title: str,
    rationale: str,
    trials: int,
    *,
    origin: CaseOrigin = CaseOrigin.GENERATED,
    failure_id: str | None = None,
) -> WorkloadCase:
    tag = sha256_bytes(canonical_json(params.model_dump()))[:8]
    return WorkloadCase(
        case_id=f"{prefix}-{tag}",
        title=title[:120],
        origin=origin,
        params=params,
        seeds=_seeds(params, trials),
        invariants=ALL_INVARIANTS,
        rationale=rationale[:1_000],
        source_failure_id=failure_id,
    )


def _listing(names: Iterable[str]) -> str:
    words = [_WORDS[n] for n in names]
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} and {words[-1]}"


def propose(
    spec: ExperimentSpec,
    results: Sequence[CaseResult],
    memory: Sequence[FailureMatch],
    avoid: Sequence[ScenarioParams] = (),
) -> list[WorkloadCase]:
    """Verified past failures first, then the scenarios that add most to what was already tried."""
    taken = {canonical_json(c.params.model_dump()) for c in spec.initial_cases}
    taken |= {canonical_json(p.model_dump()) for p in avoid}
    covered: set[Pair] = set()
    for case in spec.initial_cases:
        covered |= _coverage(features(case.params))

    chosen: list[WorkloadCase] = []
    for match in memory:
        params = match.record.scenario
        key = canonical_json(params.model_dump())
        if not match.record.verified or key in taken or runnable(params) is not None:
            continue
        if len(chosen) == MAX_FROM_MEMORY:
            break
        chosen.append(
            _case(
                "memory",
                params,
                f"Seen before: {_listing(sorted(features(params)) or ['scarce'])}",
                f"An earlier verified failure broke {match.record.invariant.value} here "
                f"({match.match_type} match, score {match.score:.2f}).",
                spec.trials,
                origin=CaseOrigin.MEMORY,
                failure_id=match.record.failure_id,
            )
        )
        taken.add(key)
        covered |= _coverage(features(params))

    suspects = _survivor_gaps(spec, results)

    def gain(option: _Option) -> tuple[float, float, bytes]:
        score = 0.0
        for item in option.covers - covered:
            score += (8.0 if len(item) == 1 else 1.0) + 0.5 * len(suspects.intersection(item))
        return (-score, option.cost, option.key)

    budget = min(MAX_PROPOSALS, len(chosen) + SEARCHED)
    while len(chosen) < budget:
        best = min((o for o in _search_space() if o.key not in taken), key=gain, default=None)
        if best is None or not best.covers - covered:
            break
        new = best.covers - covered
        single = sorted(n[0] for n in new if len(n) == 1)
        names = sorted(features(best.params))
        if single:
            reason = f"No case so far includes {_listing(single)}."
        else:
            first, second = sorted(n for n in new if len(n) == 2)[0]
            reason = f"No case so far combines {_WORDS[first]} with {_WORDS[second]}."
        chosen.append(
            _case(
                "probe",
                best.params,
                _listing(names).capitalize(),
                f"{reason} It adds {len(new)} untried combinations.",
                spec.trials,
            )
        )
        taken.add(best.key)
        covered |= best.covers
    return chosen


def _plain(value: object) -> str:
    return " ".join(_PLAIN.sub(" ", str(value or "")).split())


def parse_model_cases(
    text: str, spec: ExperimentSpec, *, limit: int = 3
) -> tuple[list[WorkloadCase], list[str]]:
    """Turns a model's JSON into cases, or into reasons why not. The vocabulary is closed."""
    if len(text) > MAX_MODEL_TEXT:
        return [], ["the reply is too long"]
    try:
        raw: Any = json.loads(text)
    except (ValueError, RecursionError):
        return [], ["the reply is not JSON"]
    if isinstance(raw, dict) and set(raw) == {"cases"}:
        raw = raw["cases"]
    if not isinstance(raw, list):
        return [], ["expected a list of cases"]

    cases: list[WorkloadCase] = []
    refused: list[str] = []
    taken = {canonical_json(c.params.model_dump()) for c in spec.initial_cases}
    for index, entry in enumerate(raw):
        if len(cases) == limit:
            refused.append(f"only the first {limit} valid cases are used")
            break
        where = f"case {index + 1}"
        if not isinstance(entry, dict) or not set(entry) <= {"title", "rationale", "params"}:
            refused.append(f"{where}: only title, rationale and params are accepted")
            continue
        try:
            params = ScenarioParams.model_validate(entry.get("params"), strict=True)
        except ValidationError as exc:
            fields = sorted({".".join(map(str, e["loc"])) or "params" for e in exc.errors()})
            refused.append(f"{where}: outside the scenario vocabulary ({', '.join(fields)[:200]})")
            continue
        if (problem := runnable(params)) is not None:
            refused.append(f"{where}: {problem}")
            continue
        key = canonical_json(params.model_dump())
        if key in taken:
            refused.append(f"{where}: already covered")
            continue
        taken.add(key)
        title = _plain(entry.get("title"))
        rationale = _plain(entry.get("rationale"))
        cases.append(_case("model", params, title or "Model proposal", rationale, spec.trials))
    return cases, refused


def discovered(
    spec: ExperimentSpec, results: Sequence[CaseResult], generated: Sequence[WorkloadCase]
) -> dict[str, list[str]]:
    """Generated cases that broke a candidate which had passed every fixed case in full."""
    fixed = {c.case_id for c in spec.initial_cases}
    exploratory = [c.case_id for c in generated]
    found: dict[str, list[str]] = {}
    for hypothesis in spec.hypotheses:
        own = [r for r in results if r.candidate_id == hypothesis.candidate_id]
        passed = {(r.case_id, r.trial) for r in own if r.verdict is Verdict.PASS}
        if any((case, t) not in passed for case in fixed for t in range(1, spec.trials + 1)):
            continue
        for case_id in exploratory:
            if any(r.case_id == case_id and r.verdict is Verdict.FAIL for r in own):
                found.setdefault(case_id, []).append(hypothesis.candidate_id)
    return found
