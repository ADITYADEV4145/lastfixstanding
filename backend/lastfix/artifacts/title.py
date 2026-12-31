"""Who holds the title. Everything here is read off finished experiments and nothing is stored."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import ValidationError

from ..contracts.models import (
    Bout,
    CandidateState,
    CaseResult,
    Champion,
    Decision,
    ExecutionMode,
    ExperimentView,
    Grave,
    TimelineRole,
    TitleView,
    Verdict,
    WorkloadCase,
)
from ..rehearsal import is_rehearsal
from .demo import PUBLISHABLE, NotPublishable, _clean
from .files import write_atomic

log = logging.getLogger("lastfix.artifacts")
SHOWN = 50


@dataclass(frozen=True, slots=True)
class Record:
    """One experiment as the database holds it, with every case that ran and every result."""

    view: ExperimentView
    cases: Sequence[WorkloadCase]
    results: Sequence[CaseResult]


def title_view(records: Sequence[Record]) -> TitleView:
    finished = [
        (record.view.decision, record)
        for record in records
        if record.view.decision is not None and record.view.state in PUBLISHABLE
    ]
    champion: Champion | None = None
    bouts: list[Bout] = []
    graves: list[Grave] = []
    for decision, record in sorted(finished, key=lambda pair: pair[0].decided_at):
        bout, champion = _bout(champion, record.view, decision)
        bouts.append(bout)
        graves += _graves(record, decision)
    return TitleView(champion=champion, bouts=bouts[::-1][:SHOWN], graves=graves[::-1][:SHOWN])


def _bout(
    before: Champion | None, view: ExperimentView, decision: Decision
) -> tuple[Bout, Champion | None]:
    outcome, after = _outcome(before, view, decision)
    titles = {h.candidate_id: h.title for h in view.spec.hypotheses}
    mine = _entered_as(before, view) if before else None
    rivals = [name for name in titles if name != mine] if mine else []
    challenger = None
    if len(rivals) == 1:
        challenger = titles[rivals[0]]
    elif decision.recommended_candidate in rivals:
        challenger = titles[decision.recommended_candidate]
    bout = Bout(
        experiment_id=view.spec.experiment_id,
        at=decision.decided_at,
        mode=view.spec.mode,
        rehearsal=is_rehearsal(view),
        outcome=outcome,
        champion_before=before.title if before else None,
        champion_after=after.title if after else None,
        challenger=challenger,
    )
    return bout, after


Outcome = Literal["crowned", "defended", "dethroned", "undecided"]


def _outcome(
    before: Champion | None, view: ExperimentView, decision: Decision
) -> tuple[Outcome, Champion | None]:
    winner = decision.recommended_candidate
    if before is None:
        return ("crowned", _crowned(view, decision, winner)) if winner else ("undecided", None)
    mine = _entered_as(before, view)
    if mine is None:
        return "undecided", before
    summary = next((c for c in decision.candidates if c.candidate_id == mine), None)
    if summary is not None and summary.gate_verdict is Verdict.FAIL:
        return "dethroned", _crowned(view, decision, winner) if winner else None
    if winner is None or not _fair(view, mine):
        return "undecided", before
    if winner == mine:
        return "defended", before.model_copy(update={"defences": before.defences + 1})
    return "dethroned", _crowned(view, decision, winner)


def _entered_as(champion: Champion, view: ExperimentView) -> str | None:
    """The champion's name in this experiment. The same bytes are the same fix."""
    names = [
        *(
            h.candidate_id
            for h in view.spec.hypotheses
            if h.replay and h.replay.patch_sha256 == champion.patch_sha256
        ),
        *(p.candidate_id for p in view.patches if p.sha256 == champion.patch_sha256),
    ]
    return names[0] if names else None


def _fair(view: ExperimentView, mine: str) -> bool:
    """Nobody wins or keeps a title because infrastructure stopped the other side."""
    stopped = {
        t.candidate_id
        for t in view.timelines
        if t.role is TimelineRole.CANDIDATE and t.state is CandidateState.ERROR
    }
    rivals = {h.candidate_id for h in view.spec.hypotheses} - {mine}
    return mine not in stopped and not (rivals and rivals <= stopped)


def _crowned(view: ExperimentView, decision: Decision, winner: str) -> Champion:
    patch = next(p for p in view.patches if p.candidate_id == winner)
    return Champion(
        experiment_id=view.spec.experiment_id,
        candidate_id=winner,
        title=next(h.title for h in view.spec.hypotheses if h.candidate_id == winner),
        patch_id=patch.patch_id,
        patch_sha256=patch.sha256,
        mode=view.spec.mode,
        rehearsal=is_rehearsal(view),
        since=decision.decided_at,
        defences=0,
    )


def _graves(record: Record, decision: Decision) -> list[Grave]:
    view, found = record.view, []
    cases = {c.case_id: c for c in record.cases}
    planned = {c.case_id for c in view.spec.initial_cases}
    for hypothesis in view.spec.hypotheses:
        own = [r for r in record.results if r.candidate_id == hypothesis.candidate_id]
        cause = next(
            (
                (r, i)
                for r in own
                if r.verdict is Verdict.FAIL and r.case_id in cases
                for i in r.invariants
                if i.verdict is Verdict.FAIL
            ),
            None,
        )
        if cause is None:
            continue
        result, broken = cause
        found.append(
            Grave(
                experiment_id=view.spec.experiment_id,
                candidate_id=hypothesis.candidate_id,
                title=hypothesis.title,
                at=decision.decided_at,
                mode=view.spec.mode,
                rehearsal=is_rehearsal(view),
                passed_planned=sum(_passed(own, case_id, view.spec.trials) for case_id in planned),
                planned=len(planned),
                case_id=result.case_id,
                case_title=cases[result.case_id].title,
                origin=result.origin,
                invariant=broken.invariant,
                observed=broken.observed,
            )
        )
    return found


def _passed(results: Sequence[CaseResult], case_id: str, trials: int) -> bool:
    mine = [r for r in results if r.case_id == case_id]
    return len({r.trial for r in mine}) >= trials and all(r.verdict is Verdict.PASS for r in mine)


def public_title(view: TitleView) -> TitleView:
    return TitleView.model_validate(_clean(view.model_dump(mode="json")))


def write_title(view: TitleView, path: Path, *, confirm: bool, allow_fake: bool = False) -> None:
    """Put the title where anonymous visitors can read it. The caller must say so explicitly."""
    if confirm is not True:
        raise NotPublishable("publishing needs an explicit confirmation")
    if not view.bouts:
        raise NotPublishable("no experiment has finished yet, so there is no title to publish")
    if not allow_fake and any(b.mode is ExecutionMode.FAKE for b in view.bouts):
        raise NotPublishable("a run on fake infrastructure cannot be published")
    write_atomic(path, public_title(view).model_dump_json(indent=2).encode())


def read_title(path: Path) -> TitleView | None:
    try:
        return TitleView.model_validate_json(path.read_bytes())
    except FileNotFoundError:
        return None
    except ValidationError:
        log.error("the published title does not match the current schema")
        return None
