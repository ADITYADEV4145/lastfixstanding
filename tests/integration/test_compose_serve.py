"""The real program over real HTTP. One rehearsal is shared, because it takes a minute."""

from __future__ import annotations

import contextlib
import json
import os
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import pytest
from lastfix.compose import head_commit
from lastfix.compose.passphrase import digest
from lastfix.compose.public import IMPORTED
from lastfix.contracts.models import DemoReport, ExperimentState, ExperimentView
from lastfix.rehearsal import WRITTEN_BY, is_rehearsal

PHRASE = "a phrase for the tests"
HEADERS = {"x-lastfix-request": "1"}


@dataclass
class Place:
    folder: Path

    @property
    def env(self) -> dict[str, str]:
        kept = {k: v for k, v in os.environ.items() if not k.startswith("LASTFIX_")}
        return kept | {
            "LASTFIX_MODE": "rehearsal",
            "LASTFIX_TRIALS": "1",
            "LASTFIX_DATA_DIR": str(self.folder / "data"),
            "LASTFIX_WEB_DIR": str(self.folder / "web"),
            "LASTFIX_OWNER_PASSPHRASE_SHA256": digest(PHRASE),
        }

    def argv(self, *args: str) -> list[str]:
        return [sys.executable, "-m", "lastfix", *args]

    def call(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(  # noqa: S603
            self.argv(*args),
            env=self.env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    def descendants(self) -> list[str]:
        """Commands of every process that still carries something of this folder."""
        found = []
        marker = str(self.folder).encode()
        for entry in Path("/proc").glob("[0-9]*"):
            with contextlib.suppress(OSError):
                command = (entry / "cmdline").read_bytes()
                if int(entry.name) != os.getpid() and marker in (
                    command + (entry / "environ").read_bytes()
                ):
                    found.append(command.replace(b"\0", b" ").decode(errors="replace"))
        return found

    @contextmanager
    def server(self) -> Iterator[tuple[subprocess.Popen[bytes], httpx.Client]]:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        with (self.folder / "server.log").open("ab") as log:
            process = subprocess.Popen(  # noqa: S603
                self.argv("serve", "--port", str(port)), env=self.env, stdout=log, stderr=log
            )
        client = httpx.Client(
            base_url=f"http://127.0.0.1:{port}", headers=HEADERS, timeout=30, trust_env=False
        )
        try:
            for _ in range(200):
                with contextlib.suppress(httpx.ConnectError):
                    client.get("/health")
                    break
                assert process.poll() is None, (self.folder / "server.log").read_text()
                time.sleep(0.05)
            yield process, client
        finally:
            client.close()
            if process.poll() is None:
                process.send_signal(signal.SIGTERM)
            try:
                process.wait(timeout=60)
            finally:
                process.kill()


def ok(answer: httpx.Response) -> Any:
    assert answer.is_success, answer.text
    return answer.json()


def approved(client: httpx.Client) -> str:
    """Everything the owner does before a run. Returns the experiment's id."""
    ok(client.post("/api/session", json={"passphrase": PHRASE}))
    body = {"repo_owner": "local", "repo_name": "lastfix", "allowed_revision": head_commit()}
    project = ok(client.post("/api/projects", json=body))["project_id"]
    issue = ok(client.post(f"/api/projects/{project}/issue-import", json={"issue_number": 1}))
    body = {"project_id": project, "goal": issue["title"], "issue_number": 1}
    experiment = str(ok(client.post("/api/experiments/plan", json=body))["spec"]["experiment_id"])
    path = f"/api/experiments/{experiment}"
    sha = ok(client.get(f"{path}/digest"))["spec_sha256"]
    assert client.post(f"{path}/approve", json={"spec_sha256": "0" * 64}).status_code == 409
    assert ok(client.post(f"{path}/approve", json={"spec_sha256": sha}))["state"] == "approved"
    return experiment


def follow(client: httpx.Client, experiment: str) -> list[dict[str, Any]]:
    events = []
    with client.stream("GET", f"/api/experiments/{experiment}/events", timeout=120) as stream:
        for line in stream.iter_lines():
            if line == "event: end":
                break
            if line.startswith("data: "):
                events.append(json.loads(line.removeprefix("data: ")))
    return events


@pytest.fixture(scope="module")
def place(tmp_path_factory: pytest.TempPathFactory) -> Place:
    place = Place(tmp_path_factory.mktemp("rehearsal"))
    (place.folder / "web").mkdir()
    (place.folder / "web" / "index.html").write_text("<title>Last Fix Standing</title>")
    return place


@pytest.fixture(scope="module")
def finished(place: Place) -> ExperimentView:
    with place.server() as (process, client):
        assert "Last Fix Standing" in client.get("/").text
        assert client.get("/api/projects").status_code == 401
        experiment = approved(client)
        path = f"/api/experiments/{experiment}"
        ok(client.post(f"{path}/run", json={"idempotency_key": "one-rehearsal"}))
        events = follow(client, experiment)
        assert [e["seq"] for e in events] == list(range(1, len(events) + 1))
        assert client.get("/api/demo/latest").status_code == 404
        view = ExperimentView.model_validate(ok(client.get(path)))
        results = ok(client.get(f"{path}/comparison"))["results"]
        assert len(results) > 30
        process.send_signal(signal.SIGTERM)
        assert process.wait(timeout=30) == 0
    assert place.descendants() == []
    return view


def test_a_rehearsal_measures_real_differences(finished: ExperimentView) -> None:
    assert finished.state is ExperimentState.COMPLETED, finished.error
    decision = finished.decision
    assert decision is not None
    assert decision.recommended_candidate == "rehearsal-hold-then-confirm"
    assert decision.counterexample_found
    rejected = next(c for c in decision.candidates if not c.qualified)
    assert rejected.candidate_id == "rehearsal-take-stock-then-pay"
    assert decision.baseline.cases_failed > 0
    assert finished.spec.mode.value == decision.mode.value == "local"


def test_a_rehearsal_cannot_pass_for_the_work_of_an_agent(finished: ExperimentView) -> None:
    assert finished.spec.planner_model == "rehearsal, prepared in advance"
    assert {r.adapter for r in finished.agent_runs} == {"fake"}
    assert {r.model for r in finished.agent_runs} == {WRITTEN_BY}
    assert {p.origin for p in finished.patches} == {"test_only"}
    assert all("Prepared in advance" in h.rationale for h in finished.spec.hypotheses)


def test_the_report_is_public_only_after_an_export(place: Place, finished: ExperimentView) -> None:
    experiment = finished.spec.experiment_id
    public = place.folder / "data" / "rehearsal" / "public" / "demo.json"

    refused = place.call("export-demo", experiment, "--yes")
    assert refused.returncode == 2 and "rehearsal" in refused.stderr
    shown = place.call("export-demo", experiment, "--allow-rehearsal")
    assert shown.returncode == 2 and "nothing was written" in shown.stdout, shown.stderr
    assert not public.exists()

    done = place.call("export-demo", experiment, "--allow-rehearsal", "--yes")
    assert done.returncode == 0, done.stderr
    with place.server() as (_, client):
        answer = client.get("/api/demo/latest")
        assert client.get("/api/session").json() == {"owner": False}
    report = DemoReport.model_validate_json(answer.content)
    assert is_rehearsal(report)
    assert report.experiment.decision == finished.decision
    assert str(place.folder) not in answer.text

    other = Place(place.folder / "elsewhere")
    assert other.call("import-demo", str(public)).returncode == 2
    taken = other.call("import-demo", str(public), "--allow-rehearsal")
    assert taken.returncode == 0 and "origin was not checked" in taken.stdout, taken.stderr
    copy = other.folder / "data" / "rehearsal" / "public" / "demo.json"
    shown_there = DemoReport.model_validate_json(copy.read_bytes())
    assert shown_there.experiment.decision is not None
    assert shown_there.experiment.decision.coverage_limits.pop() == IMPORTED
    assert shown_there == report


def test_replay_writes_the_patches_and_the_command(place: Place, finished: ExperimentView) -> None:
    shown = place.call("replay", finished.spec.experiment_id)
    assert shown.returncode == 0, shown.stderr
    assert "python -m lastfix.evaluation --trials 1 --patch " in shown.stdout
    folder = place.folder / "data" / "rehearsal" / "replay" / finished.spec.experiment_id
    assert len(list(folder.glob("*.patch"))) == 2


def test_a_server_stopped_in_the_middle_cleans_up(tmp_path: Path) -> None:
    place = Place(tmp_path)
    with place.server() as (process, client):
        experiment = approved(client)
        body = {"idempotency_key": "stopped-early"}
        ok(client.post(f"/api/experiments/{experiment}/run", json=body))
        for _ in range(600):
            if any("app.main:app" in command for command in place.descendants()):
                break
            time.sleep(0.05)
        else:
            pytest.fail("the shop was never started")
        process.send_signal(signal.SIGTERM)
        assert process.wait(timeout=40) == 0
    assert place.descendants() == []
    machines = place.folder / "data" / "rehearsal" / "machines"
    assert list((machines / "sandboxes").iterdir()) == []
    with place.server() as (_, client):
        ok(client.post("/api/session", json={"passphrase": PHRASE}))
        view = ok(client.get(f"/api/experiments/{experiment}"))
    assert view["state"] == "failed"
    assert "shut down" in view["error"]


def test_a_headless_run_refuses_a_wrong_digest(tmp_path: Path) -> None:
    place = Place(tmp_path)
    planned = place.call("run")
    assert planned.returncode == 3, planned.stderr
    assert "Nothing has run yet" in planned.stdout
    assert "Rehearsal. Prepared in advance" in planned.stdout
    refused = place.call("run", "--approve", "0" * 64)
    assert refused.returncode == 2
    assert "nothing was approved and nothing ran" in refused.stderr
    with place.server() as (_, client):
        ok(client.post("/api/session", json={"passphrase": PHRASE}))
        views = ok(client.get("/api/experiments"))
    assert [v["state"] for v in views] == ["approval_required"]
    assert views[0]["timelines"] == []


def test_a_headless_run_stops_cleanly(tmp_path: Path) -> None:
    place = Place(tmp_path)
    sha = place.call("run").stdout.split("--approve ")[1].strip()
    process = subprocess.Popen(  # noqa: S603
        place.argv("run", "--approve", sha),
        env=place.env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        text=True,
    )
    assert process.stdout is not None
    for line in process.stdout:
        if "now running" in line:
            process.send_signal(signal.SIGTERM)
            break
    rest = process.stdout.read()
    assert process.wait(timeout=40) == 130
    assert "were removed" in rest
    assert place.descendants() == []
