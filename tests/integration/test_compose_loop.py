"""A whole local experiment with the built-in agent. The endpoint is a scripted double, and the
answers it gives are the test-only reference fix, so this proves the machinery and no model."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from forkcast.compose import compose, head_commit
from forkcast.contracts.models import (
    TERMINAL_EXPERIMENT_STATES,
    Budget,
    PlanRequest,
    ProjectCreate,
)
from forkcast.lifecycle.assembly import INSTALL_VARIABLES
from forkcast.security.hashing import spec_digest
from forkcast.settings import Settings
from forkcast.workers.loop import ADAPTER, contract_knows_the_loop

from tests.unit.test_eval_support import REFERENCE, ROOT, needs_git
from tests.unit.test_orchestrator_support import plan_json
from tests.unit.test_workers_chat import openai_calls, openai_text

pytestmark = [
    needs_git,
    pytest.mark.skipif(not contract_knows_the_loop(), reason="AgentRun.adapter lacks the loop"),
]
KEY = "example-key-for-the-double"


def fixed_files(folder: Path) -> dict[str, str]:
    """What the shop's files look like with the reference fix."""
    shutil.copytree(ROOT / "demo/lastdrop/app", folder / "demo/lastdrop/app")
    patch = REFERENCE / "leased-reservation.patch"
    subprocess.run(  # noqa: S603
        ["git", "apply", "--unsafe-paths", f"--directory={folder}", str(patch)],  # noqa: S607
        cwd=folder,
        check=True,
    )
    app = folder / "demo/lastdrop"
    return {
        p.relative_to(app).as_posix(): p.read_text()
        for p in (app / "app").glob("*.py")
        if p.read_text() != (ROOT / "demo/lastdrop" / p.relative_to(app)).read_text()
    }


@pytest.fixture
def endpoint(tmp_path: Path) -> Iterator[tuple[str, list[dict[str, Any]]]]:
    files = fixed_files(tmp_path / "fixed")
    assert files
    seen: list[dict[str, Any]] = []

    class Double(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            seen.append({"key": self.headers["authorization"], "path": self.path, **body})
            coding = "tools" in body
            turns = sum(m["role"] == "assistant" for m in body["messages"])
            if not coding:
                answer = openai_text(plan_json())
            elif turns == 0:
                calls = [("write_file", {"path": p, "content": t}) for p, t in files.items()]
                answer = openai_calls(*calls)
            else:
                answer = openai_calls(("finish", {"summary": "The reference fix, by a double."}))
            raw = json.dumps(answer).encode()
            self.send_response(200)
            self.send_header("content-length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *_: Any) -> None:
            return None

    server = ThreadingHTTPServer(("127.0.0.1", 0), Double)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}", seen
    server.shutdown()


async def test_plan_code_and_measure_with_counted_requests(
    tmp_path: Path, endpoint: tuple[str, list[dict[str, Any]]]
) -> None:
    address, seen = endpoint
    env = {
        "FORKCAST_DATA_DIR": str(tmp_path / "data"),
        "FORKCAST_CODING_AGENT": ADAPTER,
        "FORKCAST_MODEL_KIND": "openai",
        "FORKCAST_MODEL": "scripted-double",
        "FORKCAST_FREE_MODELS": "scripted-double",
        "FORKCAST_MODEL_METERED": "false",
        "FORKCAST_MODEL_BASE_URL": address,
        "FORKCAST_MODEL_RPD": "50",
        "FORKCAST_LOOP_REQUESTS": "8",
        "FORKCAST_PLANNING_USD": "0",
        "FORKCAST_AGENT_ENV": "DOUBLE_KEY",
        "FORKCAST_TRIALS": "1",
        "DOUBLE_KEY": KEY,
    } | {name: os.environ[name] for name in INSTALL_VARIABLES if name in os.environ}
    composition = await compose(Settings.from_env(env), env)
    engine = composition.engine
    try:
        await engine.start()
        project = await engine.create_project(
            "owner",
            ProjectCreate(repo_owner="local", repo_name="x", allowed_revision=head_commit()),
        )
        view = await engine.plan(
            PlanRequest(
                project_id=project.project_id,
                goal="Do not oversell the last item",
                budget=Budget(max_candidates=2, max_live_sandboxes=3, wall_clock_seconds=600),
            )
        )
        experiment = view.spec.experiment_id
        await engine.approve(experiment, "owner", spec_digest(view.spec))
        await engine.run(experiment, "once-only-key-1")
        while view.state not in TERMINAL_EXPERIMENT_STATES:
            await engine.wait_for_event(experiment, view.last_event_seq, 5)
            view = await engine.get(experiment)
    finally:
        await composition.close()

    assert view.error is None and view.decision is not None, view.error
    assert {r.adapter for r in view.agent_runs} == {ADAPTER}
    assert {r.exit_code for r in view.agent_runs} == {0}
    assert all(c.qualified for c in view.decision.candidates), view.decision.explanation
    assert not view.decision.baseline.qualified
    assert len(seen) == 1 + 2 * 2
    assert {s["path"] for s in seen} == {"/v1/chat/completions"}
    assert {s["key"] for s in seen} == {f"Bearer {KEY}"}
    log = json.loads((tmp_path / "data/local/model-requests.json").read_text())
    assert len(log) == len(seen)
    assert KEY not in view.model_dump_json()
