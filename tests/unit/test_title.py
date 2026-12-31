"""Who holds the title, worked out from records made up for these tests."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from lastfix.artifacts.demo import NotPublishable
from lastfix.artifacts.title import SHOWN, Record, read_title, title_view, write_title
from lastfix.contracts import models as m
from lastfix.security.hashing import spec_digest

PASS, FAIL, INFRA = m.Verdict.PASS, m.Verdict.FAIL, m.Verdict.INFRA_ERROR
START = datetime(2026, 12, 1, tzinfo=UTC)


def case(case_id: str, origin: m.CaseOrigin = m.CaseOrigin.FIXED) -> m.WorkloadCase:
    return m.WorkloadCase(
        case_id=case_id,
        title=f"Title of {case_id}",
        origin=origin,
        params=m.ScenarioParams(),
        seeds=[1],
        invariants=[m.InvariantId.SALES_WITHIN_STOCK],
    )


FIXED = [case("rush"), case("retry")]
EXTRA = [case("crash", m.CaseOrigin.GENERATED), case("exam", m.CaseOrigin.HELDOUT)]


@dataclass
class Entry:
    """One fix: who it is, how it was judged and the cases it broke."""

    name: str
    patch: str
    gate: m.Verdict = PASS
    broke: tuple[str, ...] = ()
    replay: bool = False
    stopped: bool = False
    origin: str = "coding_agent"


@dataclass
class History:
    records: list[Record] = field(default_factory=list)

    def add(
        self,
        *entries: Entry,
        winner: str | None = None,
        tied: tuple[str, ...] = (),
        state: m.ExperimentState = m.ExperimentState.COMPLETED,
        day: int | None = None,
    ) -> str:
        experiment_id = f"exp_{len(self.records)}"
        at = START + timedelta(days=len(self.records) if day is None else day)
        self.records.append(record(experiment_id, at, entries, winner, tied, state))
        return experiment_id

    def view(self) -> m.TitleView:
        return title_view(self.records)

    def outcomes(self) -> list[tuple[str, str | None, str | None, str | None]]:
        return [
            (b.outcome, b.champion_before, b.champion_after, b.challenger)
            for b in reversed(self.view().bouts)
        ]


def record(
    experiment_id: str,
    at: datetime,
    entries: tuple[Entry, ...],
    winner: str | None,
    tied: tuple[str, ...],
    state: m.ExperimentState,
) -> Record:
    def replay(e: Entry) -> m.Replay | None:
        if not e.replay:
            return None
        return m.Replay(
            experiment_id="exp_0",
            candidate_id=e.name,
            patch_id="pat_0",
            patch_sha256=e.patch * 64,
            origin="coding_agent",
        )

    spec = m.ExperimentSpec(
        experiment_id=experiment_id,
        project_id="prj_1",
        goal="Stop selling the last item twice",
        base_commit="a" * 40,
        fixture_id="f",
        fixture_digest="f" * 64,
        lockfile_digest="e" * 64,
        evaluator_version="v1",
        mode=m.ExecutionMode.LOCAL,
        hypotheses=[
            m.Hypothesis(
                candidate_id=e.name,
                title=e.name.upper(),
                approach="x",
                rationale="x",
                expected_strength="x",
                differs_by="x",
                replay=replay(e),
            )
            for e in entries
        ],
        constraints=[
            m.HardConstraint(
                constraint_id="c", description="c", invariant=m.InvariantId.SALES_WITHIN_STOCK
            )
        ],
        initial_cases=FIXED,
        heldout_suite_version="h",
        heldout_suite_digest="d" * 64,
        trials=1,
        allowed_paths=["app/**"],
        budget=m.Budget(max_candidates=3),
    )
    patches = [
        m.PatchArtifact.model_validate(
            {
                "patch_id": f"pat_{experiment_id}_{e.name}",
                "experiment_id": experiment_id,
                "candidate_id": e.name,
                "base_commit": "a" * 40,
                "sha256": e.patch * 64,
                "size_bytes": 1,
                "changed_paths": [],
                "lines_added": 1,
                "lines_removed": 0,
                "origin": "replayed" if e.replay else e.origin,
            }
        )
        for e in entries
        if not e.stopped
    ]
    timelines = [
        m.Timeline(
            experiment_id=experiment_id,
            role=m.TimelineRole.CANDIDATE,
            candidate_id=e.name,
            mode=m.ExecutionMode.LOCAL,
            base_commit="a" * 40,
            state=m.CandidateState.ERROR if e.stopped else m.CandidateState.QUALIFIED,
        )
        for e in entries
    ]

    def summary(e: Entry) -> m.CandidateSummary:
        return m.CandidateSummary(
            candidate_id=e.name,
            qualified=e.gate is PASS,
            gate_verdict=e.gate,
            cases_passed=0,
            cases_failed=len(e.broke),
            cases_other=0,
        )

    outcome = m.DecisionOutcome.NO_WINNER
    if winner:
        outcome = m.DecisionOutcome.RECOMMENDED
    elif tied:
        outcome = m.DecisionOutcome.TIE
    elif state is m.ExperimentState.INCONCLUSIVE:
        outcome = m.DecisionOutcome.INCONCLUSIVE
    decision = m.Decision(
        experiment_id=experiment_id,
        outcome=outcome,
        recommended_candidate=winner,
        tied_candidates=list(tied),
        baseline=summary(Entry("control", "0", FAIL)),
        candidates=[summary(e) for e in entries],
        explanation="made up",
        mode=m.ExecutionMode.LOCAL,
        decided_at=at,
    )
    view = m.ExperimentView(
        spec=spec, state=state, timelines=timelines, patches=patches, decision=decision
    )
    results = [
        result(experiment_id, e.name, c, FAIL if c.case_id in e.broke else PASS)
        for e in entries
        if not e.stopped
        for c in [*FIXED, *EXTRA]
    ]
    return Record(view, [*FIXED, *EXTRA], results)


def result(experiment_id: str, name: str, item: m.WorkloadCase, verdict: m.Verdict) -> m.CaseResult:
    return m.CaseResult(
        experiment_id=experiment_id,
        timeline_id="tl",
        candidate_id=name,
        case_id=item.case_id,
        origin=item.origin,
        trial=1,
        seed=1,
        verdict=verdict,
        invariants=[
            m.InvariantResult(
                invariant=m.InvariantId.SALES_WITHIN_STOCK,
                verdict=verdict,
                expected="1 sold",
                observed=f"{name} in {item.case_id}: 2 sold",
            )
        ],
        requests_total=1,
        duration_ms=1,
        source_tree_sha256="a" * 64,
        fixture_digest="f" * 64,
        workload_digest="b" * 64,
        evaluator_version="v1",
        mode=m.ExecutionMode.LOCAL,
        started_at=START,
    )


@pytest.fixture
def history() -> History:
    history = History()
    history.add(Entry("lease", "1"), Entry("lock", "2", FAIL, ("retry", "crash")), winner="lease")
    return history


def champion(entry_gate: m.Verdict = PASS, **more: object) -> Entry:
    return Entry("lease", "1", entry_gate, replay=True, **more)  # type: ignore[arg-type]


def test_without_a_finished_experiment_there_is_no_title() -> None:
    history = History()
    assert history.view() == m.TitleView(champion=None, bouts=[], graves=[])
    history.add(Entry("a", "1"), winner="a", state=m.ExperimentState.FAILED)
    assert history.view().bouts == []


def test_the_first_winner_is_crowned(history: History) -> None:
    holder = history.view().champion
    assert holder is not None
    assert (holder.experiment_id, holder.candidate_id, holder.title) == ("exp_0", "lease", "LEASE")
    assert (holder.patch_id, holder.patch_sha256) == ("pat_exp_0_lease", "1" * 64)
    assert (holder.since, holder.defences, holder.rehearsal) == (START, 0, False)
    assert history.outcomes() == [("crowned", None, "LEASE", None)]


def test_a_defence_counts_and_keeps_where_the_fix_was_written(history: History) -> None:
    before = history.view().champion
    history.add(champion(), Entry("queue", "3"), winner="lease")
    after = history.view().champion
    assert before and after == before.model_copy(update={"defences": 1})
    assert history.outcomes()[-1] == ("defended", "LEASE", "LEASE", "QUEUE")


def test_a_better_challenger_takes_the_title(history: History) -> None:
    experiment_id = history.add(champion(), Entry("queue", "3"), winner="queue")
    holder = history.view().champion
    assert holder and (holder.experiment_id, holder.title) == (experiment_id, "QUEUE")
    assert holder.since == START + timedelta(days=1)
    assert history.outcomes()[-1] == ("dethroned", "LEASE", "QUEUE", "QUEUE")


def test_a_tie_leaves_the_champion(history: History) -> None:
    history.add(champion(), Entry("queue", "3"), tied=("lease", "queue"))
    assert history.outcomes()[-1] == ("undecided", "LEASE", "LEASE", "QUEUE")
    holder = history.view().champion
    assert holder and holder.defences == 0


def test_an_experiment_without_the_champion_moves_nothing(history: History) -> None:
    history.add(Entry("queue", "3"), Entry("other", "4", FAIL, ("rush",)), winner="queue")
    assert history.outcomes()[-1] == ("undecided", "LEASE", "LEASE", None)


@pytest.mark.parametrize("state", [m.ExperimentState.COMPLETED, m.ExperimentState.INCONCLUSIVE])
def test_a_champion_that_breaks_loses_even_without_a_successor(
    history: History, state: m.ExperimentState
) -> None:
    history.add(champion(FAIL, broke=("exam",)), Entry("queue", "3", FAIL, ("rush",)), state=state)
    assert history.view().champion is None
    assert history.outcomes()[-1] == ("dethroned", "LEASE", None, "QUEUE")
    assert {g.title for g in history.view().graves} == {"LEASE", "QUEUE", "LOCK"}
    history.add(Entry("new", "5"), winner="new")
    assert history.outcomes()[-1] == ("crowned", None, "NEW", None)


def test_infrastructure_neither_takes_nor_defends_a_title(history: History) -> None:
    history.add(champion(INFRA, stopped=True), Entry("queue", "3"), winner="queue")
    history.add(champion(), Entry("queue", "3", INFRA, stopped=True), winner="lease")
    assert [o[0] for o in history.outcomes()] == ["crowned", "undecided", "undecided"]
    holder = history.view().champion
    assert holder and (holder.title, holder.defences) == ("LEASE", 0)


def test_the_same_patch_is_the_same_fix_without_a_replay(history: History) -> None:
    history.add(Entry("lease-again", "1"), Entry("queue", "3"), winner="lease-again")
    assert history.outcomes()[-1] == ("defended", "LEASE", "LEASE", "QUEUE")


def test_the_order_is_the_order_of_the_decisions() -> None:
    history = History()
    history.add(champion(), Entry("queue", "3"), winner="lease", day=5)
    history.add(Entry("lease", "1"), winner="lease", day=1)
    view = history.view()
    assert [b.outcome for b in view.bouts] == ["defended", "crowned"]


def test_a_grave_repeats_what_was_recorded(history: History) -> None:
    (grave,) = history.view().graves
    assert (grave.experiment_id, grave.candidate_id) == ("exp_0", "lock")
    assert (grave.case_id, grave.case_title, grave.origin.value) == (
        "retry",
        "Title of retry",
        "fixed",
    )
    assert (grave.invariant.value, grave.observed) == (
        "sales_within_stock",
        "lock in retry: 2 sold",
    )
    assert (grave.passed_planned, grave.planned) == (1, 2)


def test_no_grave_without_a_recorded_failure() -> None:
    history = History()
    history.add(Entry("a", "1", FAIL), Entry("b", "2", INFRA, stopped=True))
    assert history.view().graves == []


def test_a_case_with_a_missing_trial_was_not_passed() -> None:
    history = History()
    history.add(Entry("a", "1", FAIL, ("crash",)))
    record = history.records[0]
    thin = [r for r in record.results if r.case_id != "rush"]
    (grave,) = title_view([Record(record.view, record.cases, thin)]).graves
    assert (grave.passed_planned, grave.planned) == (1, 2)


def test_a_prepared_patch_stays_a_rehearsal_when_it_is_replayed() -> None:
    history = History()
    history.add(Entry("a", "1", origin="test_only"), winner="a")
    view = history.view()
    assert view.champion and view.champion.rehearsal and view.bouts[0].rehearsal
    record = history.records[0].view
    replay = m.Replay(
        experiment_id="exp_0",
        candidate_id="a",
        patch_id="p",
        patch_sha256="1" * 64,
        origin="test_only",
    )
    hypothesis = record.spec.hypotheses[0].model_copy(update={"replay": replay})
    spec = record.spec.model_copy(update={"hypotheses": [hypothesis]})
    patch = record.patches[0].model_copy(update={"origin": "replayed"})
    again = record.model_copy(update={"spec": spec, "patches": [patch]})
    assert title_view([Record(again, [], [])]).bouts[0].rehearsal


def test_long_histories_are_cut(history: History) -> None:
    for _ in range(SHOWN + 5):
        history.add(champion(), Entry("queue", "3", FAIL, ("rush",)), winner="lease")
    view = history.view()
    assert (len(view.bouts), len(view.graves)) == (SHOWN, SHOWN)
    assert view.bouts[0].at > view.bouts[-1].at
    assert view.champion and view.champion.defences == SHOWN + 5


def test_the_public_file_is_explicit_clean_and_checked(tmp_path: Path, history: History) -> None:
    path = tmp_path / "public" / "title.json"
    view = history.view()
    grave = view.graves[0].model_copy(update={"observed": "see /home/someone/x, me@example.com"})
    view = view.model_copy(update={"graves": [grave]})
    with pytest.raises(NotPublishable):
        write_title(view, path, confirm=False)
    with pytest.raises(NotPublishable):
        write_title(History().view(), path, confirm=True)
    assert read_title(path) is None
    write_title(view, path, confirm=True)
    published = read_title(path)
    assert published and published.champion == view.champion
    assert published.graves[0].observed == "see [path], [email]"
    path.write_text('{"champion": null}')
    assert read_title(path) is None


def test_the_digest_covers_a_replay_and_older_plans_keep_theirs(history: History) -> None:
    spec = history.records[0].view.spec
    assert all("replay" not in h for h in spec.approval_digest_payload()["hypotheses"])
    history.add(champion(), Entry("queue", "3"), winner="lease")
    bout = history.records[1].view.spec
    changed = bout.model_copy(deep=True)
    replay = changed.hypotheses[0].replay
    assert replay is not None
    replay.patch_sha256 = "9" * 64
    assert spec_digest(changed) != spec_digest(bout)
