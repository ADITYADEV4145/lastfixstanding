"""Serve the built web app behind the real HTTP layer, with a test double for the engine.

Usage: uv run python tests/e2e/ui_server.py --samples samples.json --web apps/web/out --port 8765

Everything it returns is invented sample data in mode "fake". The passphrase below is
public on purpose: this server only listens on the loopback address and controls nothing.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
from pathlib import Path
from typing import Any

import uvicorn
from lastfix.api.app import create_app
from lastfix.contracts import models as m
from lastfix.contracts.interfaces import EngineError
from lastfix.security.auth import OwnerAuth
from lastfix.security.hashing import spec_digest

PASSPHRASE = "sample passphrase"


class SampleEngine:
    mode = m.ExecutionMode.FAKE

    def __init__(self, raw: dict[str, Any], demo: str | None, break_stream_at: int) -> None:
        self.raw = raw
        self.demo = demo
        self.break_stream_at = break_stream_at
        self.reports = {k: m.DemoReport.model_validate(v["demo"]) for k, v in raw.items()}
        self.views: dict[str, m.ExperimentView] = {}
        self.comparisons: dict[str, m.ComparisonView] = {}
        self.log: dict[str, list[m.Event]] = {}
        self.patches: dict[str, dict[str, str]] = {}
        self.projects: list[m.Project] = []
        self.jobs: dict[str, asyncio.Task[None]] = {}
        self.runs: dict[str, str] = {}
        self.scripts: dict[str, m.DemoReport] = {}

    def _adopt(self, name: str) -> tuple[str, m.DemoReport]:
        source = self.reports[name].experiment.spec.experiment_id
        new = m.new_id("exp")
        text = self.reports[name].model_dump_json().replace(source, new)
        self.patches[new] = self.raw[name]["patches"]
        return new, m.DemoReport.model_validate_json(text)

    def seed(self, name: str) -> str:
        new, report = self._adopt(name)
        self.views[new] = report.experiment
        self.comparisons[new] = report.comparison
        self.log[new] = report.events
        return new

    async def create_project(self, owner_id: str, body: m.ProjectCreate) -> m.Project:
        project = m.Project(owner_id=owner_id, **body.model_dump())
        self.projects.append(project)
        return project

    async def list_projects(self) -> list[m.Project]:
        return self.projects

    async def get_project(self, project_id: str) -> m.Project:
        for project in self.projects:
            if project.project_id == project_id:
                return project
        raise EngineError("not_found", "There is no such project.", 404)

    async def import_issue(self, project_id: str, number: int) -> m.IssueRef:
        await self.get_project(project_id)
        issue = self.reports["win"].experiment.spec.issue
        assert issue is not None  # noqa: S101
        return issue.model_copy(update={"number": number})

    async def plan(self, body: m.PlanRequest) -> m.ExperimentView:
        new, report = self._adopt("win")
        spec = report.experiment.spec.model_copy(
            update={"goal": body.goal, "budget": body.budget, "checkpoint_id": None}
        )
        view = m.ExperimentView(spec=spec, state=m.ExperimentState.APPROVAL_REQUIRED)
        self.views[new] = view
        self.comparisons[new] = report.comparison.model_copy(
            update={"results": [], "decision": None}
        )
        self.log[new] = report.events[:2]
        self.scripts[new] = report
        return view

    async def get(self, experiment_id: str) -> m.ExperimentView:
        view = self.views.get(experiment_id)
        if view is None:
            raise EngineError("not_found", "There is no such experiment.", 404)
        return view

    async def list_experiments(self) -> list[m.ExperimentView]:
        return list(self.views.values())

    async def approve(
        self, experiment_id: str, owner_id: str, spec_sha256: str
    ) -> m.ExperimentView:
        view = await self.get(experiment_id)
        if spec_sha256 != spec_digest(view.spec):
            raise EngineError("stale_plan", "The plan changed. Read it again and approve it.", 409)
        view.approval = m.Approval(
            experiment_id=experiment_id, approved_by=owner_id, spec_sha256=spec_sha256
        )
        view.state = m.ExperimentState.APPROVED
        return view

    async def run(self, experiment_id: str, idempotency_key: str) -> m.ExperimentView:
        view = await self.get(experiment_id)
        if self.runs.get(experiment_id) == idempotency_key:
            return view
        if view.state is not m.ExperimentState.APPROVED:
            raise EngineError("wrong_state", "Approve the plan first.", 409)
        self.runs[experiment_id] = idempotency_key
        view.state = m.ExperimentState.PREPARING
        self.jobs[experiment_id] = asyncio.create_task(self._play(experiment_id))
        return view

    async def _play(self, experiment_id: str) -> None:
        report = self.scripts[experiment_id]
        view = self.views[experiment_id]
        for event in report.events[2:]:
            await asyncio.sleep(0.03)
            if view.cancel_requested:
                view.state = m.ExperimentState.CANCELLED
                return
            self.log[experiment_id].append(event)
            if event.type is m.EventType.SPRITE_FORKED:
                view.state = m.ExperimentState.RUNNING
                view.timelines = report.experiment.timelines
        done = report.experiment.model_copy(update={"spec": view.spec, "approval": view.approval})
        self.comparisons[experiment_id] = report.comparison
        self.views[experiment_id] = done

    async def cancel(self, experiment_id: str) -> m.ExperimentView:
        view = await self.get(experiment_id)
        view.cancel_requested = True
        if experiment_id not in self.jobs:
            view.state = m.ExperimentState.CANCELLED
        return view

    async def events_after(self, experiment_id: str, seq: int, limit: int = 500) -> list[m.Event]:
        if self.break_stream_at and seq >= self.break_stream_at:
            self.break_stream_at = 0
            raise ConnectionError("planned break in the stream")
        waiting = [e for e in self.log.get(experiment_id, []) if e.seq > seq]
        return waiting[: min(limit, 5)]

    async def wait_for_event(self, experiment_id: str, seq: int, timeout_s: float) -> bool:
        await asyncio.sleep(0.02)
        return True

    async def comparison(self, experiment_id: str) -> m.ComparisonView:
        await self.get(experiment_id)
        return self.comparisons[experiment_id]

    async def read_artifact(
        self, experiment_id: str, artifact_id: str
    ) -> tuple[m.ArtifactRef, bytes]:
        view = await self.get(experiment_id)
        text = self.patches[experiment_id].get(artifact_id)
        ref = next((a for a in view.artifacts if a.artifact_id == artifact_id), None)
        if ref is None or text is None:
            raise EngineError("not_found", "There is no such file.", 404)
        return ref, text.encode()

    async def search_memory(self, project_id: str, text: str) -> list[m.FailureMatch]:
        return self.reports["win"].experiment.memory_matches

    async def list_memory(self, project_id: str) -> list[m.FailureRecord]:
        return [match.record for match in self.reports["win"].experiment.memory_matches]

    async def export(self, experiment_id: str) -> list[m.ConnectorEvidence]:
        return self.reports["win"].experiment.connector_evidence

    async def capabilities(self) -> list[m.Capability]:
        return [m.Capability(name="github", state=m.ConnectionState.CONNECTED, detail="Sample.")]

    async def latest_demo(self) -> m.DemoReport | None:
        return self.reports[self.demo] if self.demo else None

    async def title(self) -> m.TitleView:
        return m.TitleView(champion=None, bouts=[], graves=[])

    async def published_title(self) -> m.TitleView | None:
        return None

    async def list_challenges(self) -> list[m.Challenge]:
        return []


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--samples", type=Path, required=True)
    parser.add_argument("--web", type=Path, required=True)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--demo", default="win", help="a sample name, or 'none'")
    parser.add_argument("--seed", default="", help="comma separated sample names to list")
    parser.add_argument("--break-stream-at", type=int, default=0)
    args = parser.parse_args()
    engine = SampleEngine(
        json.loads(args.samples.read_text()),
        None if args.demo == "none" else args.demo,
        args.break_stream_at,
    )
    for name in filter(None, args.seed.split(",")):
        engine.seed(name)
    auth = OwnerAuth(hashlib.sha256(PASSPHRASE.encode()).hexdigest())
    app = create_app(engine, auth, web_dir=args.web, secure_cookies=False)
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
