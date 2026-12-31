"""A run that asks no model. Patches from a folder stand in for the planner and the coding agent."""

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field

from .contracts.interfaces import AgentTask, EngineError, LifecycleError, LifecycleProvider, OnLog
from .contracts.models import (
    AgentRun,
    Contract,
    DemoReport,
    ExecutionMode,
    ExperimentView,
    IssueRef,
    SandboxRef,
)
from .planner.planner import HypothesisDraft, PlanDraft, PlannerError
from .settings import REPO_ROOT

FOLDER = REPO_ROOT / "rehearsal"
PLANNED_BY = "rehearsal, prepared in advance"
WRITTEN_BY = "prepared in advance, not written by a coding agent during this run"
NOTICE = "Prepared in advance, not written by a coding agent during this run."
ISSUE_NUMBER = 1

SetName = Literal["mixed", "no-winner"]
_WANTED = re.compile(r"(?:exactly|\d+ to) (\d+) hypotheses")


class _Catalogue(Contract):
    sets: dict[SetName, Annotated[list[str], Field(min_length=3, max_length=3)]]
    fixes: dict[str, HypothesisDraft]


class Fixes:
    """The prepared fixes of one set, in the order in which a plan offers them."""

    def __init__(self, name: SetName, folder: Path = FOLDER) -> None:
        catalogue = _Catalogue.model_validate_json((folder / "fixes.json").read_bytes())
        self.drafts: list[HypothesisDraft] = []
        self._patches: dict[str, bytes] = {}
        for key in catalogue.sets[name]:
            written = catalogue.fixes[key]
            draft = written.model_copy(
                update={
                    "title": f"Rehearsal: {written.title}",
                    "rationale": f"{NOTICE} {written.rationale}",
                }
            )
            self.drafts.append(draft)
            self._patches[draft.title] = (folder / "patches" / f"{key}.patch").read_bytes()

    def patch(self, title: str) -> bytes | None:
        return self._patches.get(title)


class RehearsalPlanModel:
    """Answers every request for a plan with the same fixes, as many as were asked for."""

    metered = False
    model_id: str | None = PLANNED_BY

    def __init__(self, fixes: Fixes) -> None:
        self._fixes = fixes

    async def complete(self, system: str, prompt: str, timeout_s: float) -> str:
        wanted = _WANTED.search(system)
        if wanted is None:
            raise PlannerError("The rehearsal could not tell how many fixes to offer.")
        return PlanDraft(hypotheses=self._fixes.drafts[: int(wanted[1])]).model_dump_json()


class RehearsalAgent:
    """Applies a file from the rehearsal folder where a coding agent would have worked."""

    adapter = "fake"
    metered = False

    def __init__(self, lifecycle: LifecycleProvider, fixes: Fixes) -> None:
        self._lifecycle = lifecycle
        self._fixes = fixes

    async def implement(self, sandbox: SandboxRef, task: AgentTask, on_log: OnLog) -> AgentRun:
        if sandbox.mode is not ExecutionMode.LOCAL:
            raise LifecycleError("a rehearsal only runs on this machine")
        body = self._fixes.patch(task.hypothesis.title)
        if body is None:
            raise LifecycleError("this plan was not made by the rehearsal, so it has no patch")
        await on_log(
            "Rehearsal: applying a patch that was prepared in advance. No coding agent is running."
        )
        started = time.monotonic()
        done = await self._lifecycle.exec(
            sandbox,
            ["git", "apply", "--whitespace=nowarn", "-"],
            cwd=sandbox.workdir,
            stdin=body,
            timeout_s=min(task.timeout_s, 60),
        )
        return AgentRun(
            experiment_id=task.spec.experiment_id,
            candidate_id=task.hypothesis.candidate_id,
            adapter="fake",
            model=WRITTEN_BY,
            exit_code=done.exit_code,
            timed_out=done.timed_out,
            duration_seconds=round(time.monotonic() - started, 3),
            notes=f"{NOTICE} It came from the rehearsal folder of the repository.",
            log_tail=done.stderr.decode("utf-8", "replace")[-4_000:],
        )


class IssueFile:
    """One synthetic issue in a Markdown file: the first heading is the title."""

    def __init__(self, path: Path, number: int = ISSUE_NUMBER) -> None:
        self._path = path
        self._number = number

    async def fetch_issue(self, owner: str, repo: str, number: int) -> IssueRef:
        if number != self._number:
            raise EngineError(
                "no_such_issue",
                f"GitHub is not connected. The only issue here is number {self._number}, "
                "a synthetic one from a file.",
                404,
            )
        try:
            heading, _, body = self._path.read_text().strip().partition("\n")
        except OSError as exc:
            raise EngineError("no_such_issue", "The issue file could not be read.", 404) from exc
        return IssueRef(
            repo_owner=owner,
            repo_name=repo,
            number=number,
            title=heading.lstrip("# ")[:300],
            body=body.strip()[:20_000],
            html_url=f"local:{self._path.name}",
            source="local_fixture",
        )


def is_rehearsal(record: ExperimentView | DemoReport) -> bool:
    """True when anything in the record was prepared instead of made by the planner or an agent."""
    view = record.experiment if isinstance(record, DemoReport) else record
    return (
        view.spec.planner_model == PLANNED_BY
        or any(h.replay and h.replay.origin == "test_only" for h in view.spec.hypotheses)
        or any(run.adapter == "fake" for run in view.agent_runs)
        or any(patch.origin == "test_only" for patch in view.patches)
    )
