from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from ..contracts.models import (
    ExecutionMode,
    FailureMatch,
    FailureRecord,
    InvariantId,
    ScenarioParams,
)
from ..orchestrator.store import Store
from ..security.redact import redact


class UnverifiedFailure(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class _Trait:
    name: str
    words: frozenset[str]
    present: Callable[[ScenarioParams], bool]


def _trait(name: str, words: str, present: Callable[[ScenarioParams], bool]) -> _Trait:
    return _Trait(name, frozenset(words.split()), present)


TRAITS = (
    _trait(
        "many buyers at once",
        "race races racing concurrent concurrency concurrently simultaneous simultaneously "
        "oversell oversold overselling flash",
        lambda p: p.buyers > max(1, p.initial_stock) and p.arrival != "staggered",
    ),
    _trait(
        "repeated requests",
        "duplicate duplicates duplicated retry retries retried repeat repeated idempotent "
        "idempotency twice",
        lambda p: p.duplicates_per_request > 1,
    ),
    _trait(
        "several server processes",
        "process processes multiprocess multi worker workers replicas instances",
        lambda p: p.server_workers > 1,
    ),
    _trait(
        "restart during authorisation",
        "restart restarts restarted crash crashes crashed kill killed recovery",
        lambda p: p.restart_during_auth,
    ),
    _trait(
        "authorisation declined",
        "decline declines declined refused",
        lambda p: p.auth_decline_first > 0,
    ),
    _trait(
        "authoriser errors",
        "error errors unavailable outage timeout timeouts fails 503",
        lambda p: p.auth_error_first > 0,
    ),
    _trait(
        "larger quantities",
        "quantity quantities bulk multiple units",
        lambda p: p.quantity > 1,
    ),
)
_WORD = re.compile(r"[a-z0-9]{3,}")
_COMMON = frozenset(
    "the and for with that this from when then are was were has have had can could should would "
    "not one two out its our you your any all but who how why may order orders request requests "
    "item items buyer buyers case".split()
)


def _words(text: str) -> frozenset[str]:
    return frozenset(_WORD.findall(text.lower().replace("_", " ")))


def _overlap(left: frozenset[str], right: frozenset[str]) -> float:
    return len(left & right) / len(left | right) if left and right else 0.0


def _record_text(record: FailureRecord) -> str:
    return f"{record.description} {record.architecture} {record.invariant.value} {record.observed}"


class LocalFailureMemory:
    """Matches on scenario traits and shared words. It does not understand meaning, and says so."""

    def __init__(self, store: Store, mode: ExecutionMode | None = None) -> None:
        self._store = store
        self._mode = mode

    async def save(self, record: FailureRecord) -> None:
        if not record.verified:
            raise UnverifiedFailure("only failures confirmed by the evaluator are remembered")
        clean = record.model_copy(
            update={
                "description": redact(record.description, 2_000),
                "architecture": redact(record.architecture, 500),
                "observed": redact(record.observed, 1_000),
            }
        )
        with self._store.tx() as tx:
            tx.save_failure(clean)

    def _records(self, project_id: str) -> list[FailureRecord]:
        return [
            r
            for r in self._store.failures(project_id)
            if r.verified and (self._mode is None or r.mode is self._mode)
        ]

    async def list_records(self, project_id: str) -> list[FailureRecord]:
        """Everything remembered for a project, newest first."""
        return self._records(project_id)[::-1]

    async def search(self, project_id: str, text: str, limit: int = 5) -> list[FailureMatch]:
        words = _words(text)
        wanted = {t.name for t in TRAITS if t.words & words}
        terms = words - _COMMON
        matches = []
        for record in self._records(project_id):
            has = {t.name for t in TRAITS if t.present(record.scenario)}
            shared_traits = sorted(wanted & has)
            record_terms = _words(_record_text(record)) - _COMMON
            shared_terms = sorted(terms & record_terms)
            if not shared_traits and len(shared_terms) < 2:
                continue
            score = 0.7 * _overlap(frozenset(wanted), frozenset(has)) + 0.3 * (
                len(shared_terms) / max(1, len(terms))
            )
            reasons = []
            if shared_traits:
                reasons.append("same kind of scenario: " + ", ".join(shared_traits))
            if shared_terms:
                reasons.append("shared words: " + ", ".join(shared_terms[:8]))
            matches.append(_match(record, score, "; ".join(reasons)))
        return _best(matches, limit)

    async def similar(
        self, project_id: str, scenario: ScenarioParams, invariant: InvariantId, limit: int = 5
    ) -> list[FailureMatch]:
        """Records whose scenario agrees with this one, field by field."""
        fields = list(ScenarioParams.model_fields)
        matches = []
        for record in self._records(project_id):
            if record.invariant is not invariant:
                continue
            same = [f for f in fields if getattr(record.scenario, f) == getattr(scenario, f)]
            matches.append(
                _match(
                    record,
                    len(same) / len(fields),
                    f"broke {invariant.value}; {len(same)} of {len(fields)} settings agree",
                )
            )
        return _best(matches, limit)


def _match(record: FailureRecord, score: float, reason: str) -> FailureMatch:
    return FailureMatch(
        record=record, score=round(score, 4), match_type="structured", reason=reason[:500]
    )


def _best(matches: list[FailureMatch], limit: int) -> list[FailureMatch]:
    """Highest first, one match for each scenario and invariant."""
    ordered = sorted(matches, key=lambda m: (-m.score, m.record.created_at, m.record.failure_id))
    kept: dict[tuple[str, str], FailureMatch] = {}
    for match in ordered:
        record = match.record
        kept.setdefault((record.scenario.model_dump_json(), record.invariant.value), match)
    return list(kept.values())[: max(0, limit)]
