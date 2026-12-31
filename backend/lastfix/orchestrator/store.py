from __future__ import annotations

import asyncio
import fcntl
import json
import sqlite3
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, TypeVar

from ..contracts.models import (
    CANDIDATE_TRANSITIONS,
    EXPERIMENT_TRANSITIONS,
    AgentRun,
    Approval,
    ArtifactRef,
    CandidateState,
    CaseOrigin,
    CaseResult,
    Challenge,
    CheckpointRef,
    ConnectorEvidence,
    Contract,
    Decision,
    Event,
    EventType,
    ExecutionMode,
    ExperimentSpec,
    ExperimentState,
    ExperimentView,
    FailureMatch,
    FailureRecord,
    IssueRef,
    PatchArtifact,
    Project,
    SandboxRef,
    Timeline,
    WorkloadCase,
    utcnow,
)
from ..security.redact import redact
from .migrations import MIGRATIONS

T = TypeVar("T", bound=Contract)
# What a view may show of the facts. The rest is for the engine itself.
SHOWN_FACTS = frozenset(
    {
        "parallelism",
        "peak_live_sandboxes",
        "template_git_head",
        "template_tree_before",
        "template_tree_after",
        "failures_remembered",
    }
)
SHOWN_FACT_PREFIX = "evaluated_tree:"
SandboxState = Literal["planned", "live", "destroyed", "orphaned"]


class StoreError(Exception):
    pass


class NotFound(StoreError):
    pass


class InvalidTransition(StoreError):
    pass


class DuplicateKey(StoreError):
    pass


@dataclass(frozen=True, slots=True)
class SandboxRow:
    name: str
    experiment_id: str
    role: str
    state: SandboxState
    ref: SandboxRef | None
    note: str | None


def brief(text: str, limit: int) -> str:
    """Redacted and cut at the end. `redact` alone keeps the end, which suits logs."""
    return redact(text, len(text) + 1)[:limit]


def _with_reason(message: str, reason: str | None) -> str:
    return f"{message}: {reason}" if reason else message


def scrub(value: Any) -> Any:
    """Redact every string in event data, however deeply it is nested."""
    if isinstance(value, str):
        return brief(value, 4_000)
    if isinstance(value, dict):
        return {str(k): scrub(v) for k, v in value.items()}
    if isinstance(value, list | tuple | set | frozenset):
        return [scrub(v) for v in value]
    return value


class Tx:
    """Writes that commit together. Only `Store.tx` creates one."""

    def __init__(self, db: sqlite3.Connection) -> None:
        self._db = db
        self.touched: set[str] = set()

    def _state(self, experiment_id: str) -> tuple[ExperimentState, ExecutionMode]:
        row = self._db.execute(
            "SELECT state, mode FROM experiments WHERE experiment_id = ?", (experiment_id,)
        ).fetchone()
        if row is None:
            raise NotFound(f"no experiment {experiment_id}")
        return ExperimentState(row["state"]), ExecutionMode(row["mode"])

    def event(
        self,
        experiment_id: str,
        type_: EventType,
        message: str = "",
        *,
        data: dict[str, Any] | None = None,
        timeline_id: str | None = None,
        candidate_id: str | None = None,
    ) -> Event:
        _, mode = self._state(experiment_id)
        row = self._db.execute(
            "UPDATE experiments SET last_seq = last_seq + 1 WHERE experiment_id = ? "
            "RETURNING last_seq",
            (experiment_id,),
        ).fetchone()
        event = Event(
            seq=row["last_seq"],
            experiment_id=experiment_id,
            type=type_,
            timeline_id=timeline_id,
            candidate_id=candidate_id,
            message=brief(message, 2_000),
            data=scrub(data or {}),
            mode=mode,
        )
        self._db.execute(
            "INSERT INTO events(experiment_id, seq, type, body) VALUES (?, ?, ?, ?)",
            (experiment_id, event.seq, type_.value, event.model_dump_json()),
        )
        self.touched.add(experiment_id)
        return event

    def add_project(self, project: Project) -> None:
        self._db.execute(
            "INSERT INTO projects(project_id, owner_id, body, created_at) VALUES (?, ?, ?, ?)",
            (
                project.project_id,
                project.owner_id,
                project.model_dump_json(),
                project.created_at.isoformat(),
            ),
        )

    def save_issue(self, project_id: str, issue: IssueRef) -> None:
        self._db.execute(
            "INSERT INTO issues(project_id, number, body) VALUES (?, ?, ?) "
            "ON CONFLICT(project_id, number) DO UPDATE SET body = excluded.body",
            (project_id, issue.number, issue.model_dump_json()),
        )

    def add_experiment(self, spec: ExperimentSpec) -> None:
        self._db.execute(
            "INSERT INTO experiments(experiment_id, project_id, state, mode, spec, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                spec.experiment_id,
                spec.project_id,
                ExperimentState.DRAFT.value,
                spec.mode.value,
                spec.model_dump_json(),
                spec.created_at.isoformat(),
            ),
        )
        self.event(spec.experiment_id, EventType.EXPERIMENT_CREATED, "Experiment created")

    def move(
        self,
        experiment_id: str,
        to: ExperimentState,
        message: str = "",
        *,
        error: str | None = None,
    ) -> None:
        current, _ = self._state(experiment_id)
        if to not in EXPERIMENT_TRANSITIONS[current]:
            raise InvalidTransition(f"{current.value} cannot become {to.value}")
        clean = brief(error, 2_000) if error else None
        self._db.execute(
            "UPDATE experiments SET state = ?, error = COALESCE(?, error) WHERE experiment_id = ?",
            (to.value, clean, experiment_id),
        )
        self.event(
            experiment_id,
            EventType.EXPERIMENT_STATE,
            _with_reason(message or f"The experiment is now {to.value.replace('_', ' ')}", clean),
            data={"state": to.value, "previous": current.value},
        )

    def set_checkpoint(self, experiment_id: str, checkpoint_id: str) -> None:
        self._db.execute(
            "UPDATE experiments SET spec = json_set(spec, '$.checkpoint_id', ?) "
            "WHERE experiment_id = ?",
            (checkpoint_id, experiment_id),
        )

    def request_cancel(self, experiment_id: str) -> bool:
        done = self._db.execute(
            "UPDATE experiments SET cancel_requested = 1 "
            "WHERE experiment_id = ? AND cancel_requested = 0",
            (experiment_id,),
        )
        return done.rowcount == 1

    def add_approval(self, approval: Approval) -> None:
        self._db.execute(
            "INSERT INTO approvals(experiment_id, body) VALUES (?, ?)",
            (approval.experiment_id, approval.model_dump_json()),
        )

    def add_run_key(self, experiment_id: str, key: str) -> None:
        try:
            self._db.execute(
                "INSERT INTO run_keys(idempotency_key, experiment_id, created_at) VALUES (?, ?, ?)",
                (key, experiment_id, utcnow().isoformat()),
            )
        except sqlite3.IntegrityError as exc:
            raise DuplicateKey(key) from exc

    def add_timeline(self, timeline: Timeline) -> None:
        self._db.execute(
            "INSERT INTO timelines(timeline_id, experiment_id, position, state, body) "
            "VALUES (?, ?, (SELECT COUNT(*) FROM timelines WHERE experiment_id = ?), ?, ?)",
            (
                timeline.timeline_id,
                timeline.experiment_id,
                timeline.experiment_id,
                timeline.state.value,
                timeline.model_dump_json(),
            ),
        )
        self._timeline_event(timeline, None, "")

    def update_timeline(
        self,
        timeline_id: str,
        *,
        to: CandidateState | None = None,
        message: str = "",
        **fields: Any,
    ) -> Timeline:
        row = self._db.execute(
            "SELECT body FROM timelines WHERE timeline_id = ?", (timeline_id,)
        ).fetchone()
        if row is None:
            raise NotFound(f"no timeline {timeline_id}")
        timeline = Timeline.model_validate_json(row["body"])
        before = timeline.state
        if to is not None:
            if to not in CANDIDATE_TRANSITIONS[before]:
                raise InvalidTransition(f"{before.value} cannot become {to.value}")
            fields["state"] = to
            if not CANDIDATE_TRANSITIONS[to]:
                fields.setdefault("ended_at", utcnow())
        if fields.get("error"):
            fields["error"] = brief(str(fields["error"]), 2_000)
        timeline = Timeline.model_validate({**timeline.model_dump(), **fields})
        self._db.execute(
            "UPDATE timelines SET state = ?, body = ? WHERE timeline_id = ?",
            (timeline.state.value, timeline.model_dump_json(), timeline_id),
        )
        if to is not None:
            self._timeline_event(timeline, before, message)
        return timeline

    def _timeline_event(
        self, timeline: Timeline, before: CandidateState | None, message: str
    ) -> None:
        data = {"state": timeline.state.value}
        if before is not None:
            data["previous"] = before.value
        text = message or f"{timeline.candidate_id} is now {timeline.state.value.replace('_', ' ')}"
        self.event(
            timeline.experiment_id,
            EventType.TIMELINE_STATE,
            _with_reason(text, timeline.error),
            data=data,
            timeline_id=timeline.timeline_id,
            candidate_id=timeline.candidate_id,
        )

    def save_patch(self, patch: PatchArtifact) -> None:
        self._db.execute(
            "INSERT INTO patches(patch_id, experiment_id, candidate_id, body) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(patch_id) DO UPDATE SET body = excluded.body",
            (patch.patch_id, patch.experiment_id, patch.candidate_id, patch.model_dump_json()),
        )

    def add_agent_run(self, run: AgentRun) -> None:
        self._db.execute(
            "INSERT INTO agent_runs(agent_run_id, experiment_id, body) VALUES (?, ?, ?)",
            (run.agent_run_id, run.experiment_id, run.model_dump_json()),
        )

    def add_case(self, experiment_id: str, case: WorkloadCase) -> None:
        self._db.execute(
            "INSERT INTO cases(experiment_id, case_id, origin, body) VALUES (?, ?, ?, ?)",
            (experiment_id, case.case_id, case.origin.value, case.model_dump_json()),
        )

    def add_result(self, result: CaseResult) -> bool:
        done = self._db.execute(
            "INSERT OR IGNORE INTO case_results(result_id, experiment_id, body) VALUES (?, ?, ?)",
            (result.result_id, result.experiment_id, result.model_dump_json()),
        )
        return done.rowcount == 1

    def save_decision(self, decision: Decision) -> None:
        self._db.execute(
            "INSERT INTO decisions(experiment_id, body) VALUES (?, ?)",
            (decision.experiment_id, decision.model_dump_json()),
        )

    def add_artifact(self, ref: ArtifactRef) -> None:
        self._db.execute(
            "INSERT INTO artifacts(artifact_id, experiment_id, filename, body) VALUES (?, ?, ?, ?)",
            (ref.artifact_id, ref.experiment_id, ref.filename, ref.model_dump_json()),
        )

    def plan_sandbox(self, name: str, experiment_id: str, role: str) -> None:
        self._db.execute(
            "INSERT INTO sandboxes(name, experiment_id, role, state, created_at) "
            "VALUES (?, ?, ?, 'planned', ?)",
            (name, experiment_id, role, utcnow().isoformat()),
        )

    def record_sandbox(self, ref: SandboxRef, note: str | None = None) -> None:
        done = self._db.execute(
            "INSERT INTO sandboxes(name, experiment_id, role, state, ref, note, created_at) "
            "VALUES (?, ?, ?, 'live', ?, ?, ?) ON CONFLICT(name) DO UPDATE SET "
            "state = 'live', ref = excluded.ref, note = excluded.note "
            "WHERE experiment_id = excluded.experiment_id",
            (
                ref.name,
                ref.experiment_id,
                ref.role,
                ref.model_dump_json(),
                note,
                utcnow().isoformat(),
            ),
        )
        if done.rowcount != 1:
            raise StoreError(f"sandbox {ref.name} belongs to another experiment")

    def end_sandbox(self, name: str, state: SandboxState, note: str | None = None) -> None:
        self._db.execute(
            "UPDATE sandboxes SET state = ?, note = COALESCE(?, note), ended_at = ? WHERE name = ?",
            (state, brief(note, 500) if note else None, utcnow().isoformat(), name),
        )

    def set_fact(self, experiment_id: str, name: str, value: Any) -> None:
        self._db.execute(
            "INSERT INTO facts(experiment_id, name, value) VALUES (?, ?, ?) "
            "ON CONFLICT(experiment_id, name) DO UPDATE SET value = excluded.value",
            (experiment_id, name, json.dumps(value)),
        )

    def save_evidence(self, evidence: ConnectorEvidence, experiment_id: str | None = None) -> None:
        self._db.execute(
            "INSERT INTO connector_evidence(evidence_id, experiment_id, body) VALUES (?, ?, ?) "
            "ON CONFLICT(evidence_id) DO UPDATE SET "
            "experiment_id = COALESCE(excluded.experiment_id, experiment_id)",
            (evidence.evidence_id, experiment_id, evidence.model_dump_json()),
        )

    def save_failure(self, record: FailureRecord) -> None:
        self._db.execute(
            "INSERT OR IGNORE INTO failure_records"
            "(failure_id, project_id, experiment_id, candidate_id, case_id, invariant, body) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                record.failure_id,
                record.project_id,
                record.experiment_id,
                record.candidate_id,
                record.case_id,
                record.invariant.value,
                record.model_dump_json(),
            ),
        )

    def add_challenge(self, challenge: Challenge, *, since: datetime, limit: int) -> bool:
        """False when `limit` challenges have already come in after `since`."""
        done = self._db.execute(
            "INSERT INTO challenges(challenge_id, text, name, at, state, experiment_id) "
            "SELECT ?, ?, ?, ?, ?, ? WHERE (SELECT COUNT(*) FROM challenges WHERE at > ?) < ?",
            (
                challenge.challenge_id,
                challenge.text,
                challenge.name,
                challenge.at.isoformat(),
                challenge.state,
                challenge.experiment_id,
                since.isoformat(),
                limit,
            ),
        )
        return done.rowcount == 1

    def settle_challenge(
        self,
        challenge_id: str,
        state: Literal["planned", "declined"],
        experiment_id: str | None = None,
    ) -> None:
        """A challenge is answered once."""
        done = self._db.execute(
            "UPDATE challenges SET state = ?, experiment_id = ? "
            "WHERE challenge_id = ? AND state = 'waiting'",
            (state, experiment_id, challenge_id),
        )
        if done.rowcount != 1:
            raise InvalidTransition(f"challenge {challenge_id} is not waiting")


class Store:
    """One process, one connection, one writer. A lock file keeps a second controller out."""

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock_file = open(path.with_suffix(path.suffix + ".lock"), "w")  # noqa: SIM115
        try:
            fcntl.flock(self._lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            self._lock_file.close()
            raise StoreError("another controller is already using this database") from exc
        self._lock = threading.RLock()
        self._in_tx = False
        self._waiters: dict[str, set[tuple[asyncio.AbstractEventLoop, asyncio.Event]]] = {}
        self._db = sqlite3.connect(path, isolation_level=None, check_same_thread=False, timeout=10)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode = WAL")
        self._db.execute("PRAGMA synchronous = NORMAL")
        self._db.execute("PRAGMA foreign_keys = ON")
        try:
            self._migrate()
        except BaseException:
            self.close()
            raise

    def _migrate(self) -> None:
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations("
            "version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL) STRICT"
        )
        row = self._db.execute("SELECT MAX(version) AS v FROM schema_migrations").fetchone()
        current = row["v"] or 0
        if current > len(MIGRATIONS):
            raise StoreError("the database was written by a newer version of Last Fix Standing")
        for version, script in enumerate(MIGRATIONS[current:], start=current + 1):
            self._db.execute("BEGIN IMMEDIATE")
            try:
                for statement in script.split(";"):
                    if statement.strip():
                        self._db.execute(statement)
                self._db.execute(
                    "INSERT INTO schema_migrations(version, applied_at) VALUES (?, ?)",
                    (version, utcnow().isoformat()),
                )
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
            self._db.execute("COMMIT")

    def close(self) -> None:
        with self._lock:
            self._db.close()
            self._lock_file.close()

    @contextmanager
    def tx(self) -> Iterator[Tx]:
        with self._lock:
            if self._in_tx:
                raise StoreError("transactions do not nest")
            self._in_tx = True
            tx = Tx(self._db)
            try:
                self._db.execute("BEGIN IMMEDIATE")
                try:
                    yield tx
                except BaseException:
                    self._db.execute("ROLLBACK")
                    raise
                self._db.execute("COMMIT")
            finally:
                self._in_tx = False
        for experiment_id in tx.touched:
            self._wake(experiment_id)

    def _wake(self, experiment_id: str) -> None:
        with self._lock:
            waiters = list(self._waiters.get(experiment_id, ()))
        for loop, flag in waiters:
            if not loop.is_closed():
                loop.call_soon_threadsafe(flag.set)

    async def wait_for_event(self, experiment_id: str, seq: int, timeout_s: float) -> bool:
        waiter = (asyncio.get_running_loop(), asyncio.Event())
        with self._lock:
            self._waiters.setdefault(experiment_id, set()).add(waiter)
        try:
            async with asyncio.timeout(timeout_s):
                while self.last_seq(experiment_id) <= seq:
                    await waiter[1].wait()
                    waiter[1].clear()
            return True
        except TimeoutError:
            return False
        finally:
            with self._lock:
                group = self._waiters[experiment_id]
                group.discard(waiter)
                if not group:
                    del self._waiters[experiment_id]

    def _rows(self, sql: str, *args: Any) -> list[sqlite3.Row]:
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    def _bodies(self, model: type[T], sql: str, *args: Any) -> list[T]:
        return [model.model_validate_json(r["body"]) for r in self._rows(sql, *args)]

    def last_seq(self, experiment_id: str) -> int:
        rows = self._rows("SELECT last_seq FROM experiments WHERE experiment_id = ?", experiment_id)
        if not rows:
            raise NotFound(f"no experiment {experiment_id}")
        return int(rows[0]["last_seq"])

    def project(self, project_id: str) -> Project:
        found = self._bodies(Project, "SELECT body FROM projects WHERE project_id = ?", project_id)
        if not found:
            raise NotFound(f"no project {project_id}")
        return found[0]

    def projects(self) -> list[Project]:
        return self._bodies(Project, "SELECT body FROM projects ORDER BY created_at, project_id")

    def issue(self, project_id: str, number: int) -> IssueRef | None:
        found = self._bodies(
            IssueRef,
            "SELECT body FROM issues WHERE project_id = ? AND number = ?",
            project_id,
            number,
        )
        return found[0] if found else None

    def state(self, experiment_id: str) -> ExperimentState:
        rows = self._rows("SELECT state FROM experiments WHERE experiment_id = ?", experiment_id)
        if not rows:
            raise NotFound(f"no experiment {experiment_id}")
        return ExperimentState(rows[0]["state"])

    def experiments_in(self, states: frozenset[ExperimentState]) -> list[str]:
        wanted = json.dumps([s.value for s in states])
        rows = self._rows(
            "SELECT experiment_id FROM experiments "
            "WHERE state IN (SELECT value FROM json_each(?)) ORDER BY created_at",
            wanted,
        )
        return [r["experiment_id"] for r in rows]

    def experiment_ids(self) -> list[str]:
        rows = self._rows("SELECT experiment_id FROM experiments ORDER BY created_at DESC")
        return [r["experiment_id"] for r in rows]

    def run_key(self, experiment_id: str) -> str | None:
        rows = self._rows(
            "SELECT idempotency_key FROM run_keys WHERE experiment_id = ?", experiment_id
        )
        return str(rows[0]["idempotency_key"]) if rows else None

    def view(self, experiment_id: str) -> ExperimentView:
        with self._lock:
            rows = self._rows("SELECT * FROM experiments WHERE experiment_id = ?", experiment_id)
            if not rows:
                raise NotFound(f"no experiment {experiment_id}")
            row = rows[0]
            facts = self.facts(experiment_id)
            approvals = self._bodies(
                Approval, "SELECT body FROM approvals WHERE experiment_id = ?", experiment_id
            )
            return ExperimentView(
                spec=ExperimentSpec.model_validate_json(row["spec"]),
                state=ExperimentState(row["state"]),
                approval=approvals[0] if approvals else None,
                cancel_requested=bool(row["cancel_requested"]),
                timelines=self.timelines(experiment_id),
                patches=self.patches(experiment_id),
                agent_runs=self._bodies(
                    AgentRun,
                    "SELECT body FROM agent_runs WHERE experiment_id = ? ORDER BY rowid",
                    experiment_id,
                ),
                generated_cases=[
                    c
                    for c in self.cases(experiment_id)
                    if c.origin in (CaseOrigin.MEMORY, CaseOrigin.GENERATED)
                ],
                decision=self.decision(experiment_id),
                artifacts=self.artifacts(experiment_id),
                template=SandboxRef.model_validate(facts["template"])
                if "template" in facts
                else None,
                checkpoint=CheckpointRef.model_validate(facts["checkpoint"])
                if "checkpoint" in facts
                else None,
                connector_evidence=self.evidence(experiment_id),
                memory_matches=[FailureMatch.model_validate(m) for m in facts.get("memory", [])],
                facts={
                    name: value
                    for name, value in sorted(facts.items())
                    if name in SHOWN_FACTS or name.startswith(SHOWN_FACT_PREFIX)
                },
                last_event_seq=row["last_seq"],
                error=row["error"],
            )

    def timelines(self, experiment_id: str) -> list[Timeline]:
        return self._bodies(
            Timeline,
            "SELECT body FROM timelines WHERE experiment_id = ? ORDER BY position",
            experiment_id,
        )

    def patches(self, experiment_id: str) -> list[PatchArtifact]:
        return self._bodies(
            PatchArtifact,
            "SELECT body FROM patches WHERE experiment_id = ? ORDER BY candidate_id",
            experiment_id,
        )

    def cases(self, experiment_id: str) -> list[WorkloadCase]:
        return self._bodies(
            WorkloadCase,
            "SELECT body FROM cases WHERE experiment_id = ? ORDER BY rowid",
            experiment_id,
        )

    def results(self, experiment_id: str) -> list[CaseResult]:
        return self._bodies(
            CaseResult,
            "SELECT body FROM case_results WHERE experiment_id = ? ORDER BY rowid",
            experiment_id,
        )

    def decision(self, experiment_id: str) -> Decision | None:
        found = self._bodies(
            Decision, "SELECT body FROM decisions WHERE experiment_id = ?", experiment_id
        )
        return found[0] if found else None

    def artifacts(self, experiment_id: str) -> list[ArtifactRef]:
        return self._bodies(
            ArtifactRef,
            "SELECT body FROM artifacts WHERE experiment_id = ? ORDER BY rowid",
            experiment_id,
        )

    def artifact(self, experiment_id: str, artifact_id: str) -> ArtifactRef:
        found = self._bodies(
            ArtifactRef,
            "SELECT body FROM artifacts WHERE experiment_id = ? AND artifact_id = ?",
            experiment_id,
            artifact_id,
        )
        if not found:
            raise NotFound(f"no artifact {artifact_id}")
        return found[0]

    def events_after(self, experiment_id: str, seq: int, limit: int) -> list[Event]:
        return self._bodies(
            Event,
            "SELECT body FROM events WHERE experiment_id = ? AND seq > ? ORDER BY seq LIMIT ?",
            experiment_id,
            seq,
            limit,
        )

    def sandboxes(self, experiment_id: str) -> list[SandboxRow]:
        rows = self._rows(
            "SELECT * FROM sandboxes WHERE experiment_id = ? ORDER BY rowid", experiment_id
        )
        return [
            SandboxRow(
                name=r["name"],
                experiment_id=r["experiment_id"],
                role=r["role"],
                state=r["state"],
                ref=SandboxRef.model_validate_json(r["ref"]) if r["ref"] else None,
                note=r["note"],
            )
            for r in rows
        ]

    def experiments_with_leftovers(self) -> list[str]:
        rows = self._rows("SELECT DISTINCT experiment_id FROM sandboxes WHERE state != 'destroyed'")
        return [r["experiment_id"] for r in rows]

    def facts(self, experiment_id: str) -> dict[str, Any]:
        rows = self._rows("SELECT name, value FROM facts WHERE experiment_id = ?", experiment_id)
        return {r["name"]: json.loads(r["value"]) for r in rows}

    def evidence(self, experiment_id: str) -> list[ConnectorEvidence]:
        return self._bodies(
            ConnectorEvidence,
            "SELECT body FROM connector_evidence WHERE experiment_id = ? ORDER BY rowid",
            experiment_id,
        )

    def evidence_by_id(self, evidence_id: str) -> ConnectorEvidence | None:
        found = self._bodies(
            ConnectorEvidence,
            "SELECT body FROM connector_evidence WHERE evidence_id = ?",
            evidence_id,
        )
        return found[0] if found else None

    def challenges(self) -> list[Challenge]:
        rows = self._rows("SELECT * FROM challenges ORDER BY at DESC, rowid DESC")
        return [Challenge.model_validate(dict(r)) for r in rows]

    def challenge(self, challenge_id: str) -> Challenge:
        rows = self._rows("SELECT * FROM challenges WHERE challenge_id = ?", challenge_id)
        if not rows:
            raise NotFound(f"no challenge {challenge_id}")
        return Challenge.model_validate(dict(rows[0]))

    def failures(self, project_id: str) -> list[FailureRecord]:
        return self._bodies(
            FailureRecord,
            "SELECT body FROM failure_records WHERE project_id = ? ORDER BY rowid",
            project_id,
        )


OnEvidence = Callable[[ConnectorEvidence], None]
