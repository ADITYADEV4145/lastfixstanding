from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from forkcast.api.app import create_app
from forkcast.contracts import models as m
from forkcast.security.auth import OwnerAuth
from test_orchestrator_support import COMMIT, Lab

PHRASE = "correct horse battery"
HEADERS = {"x-forkcast-request": "1"}


@pytest.fixture
async def lab(tmp_path: Path) -> AsyncIterator[Lab]:
    lab = Lab(tmp_path)
    await lab.engine.start()
    yield lab
    await lab.engine.close()


@pytest.fixture
async def client(lab: Lab) -> AsyncIterator[httpx.AsyncClient]:
    auth = OwnerAuth(hashlib.sha256(PHRASE.encode()).hexdigest())
    app = create_app(lab.engine, auth, secure_cookies=False)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://test", headers=HEADERS
    ) as client:
        yield client


def parse(stream: str) -> tuple[list[dict[str, Any]], bool]:
    events, ended = [], False
    for block in stream.split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        if fields.get("event") == "forkcast":
            body = json.loads(fields["data"])
            assert int(fields["id"]) == body["seq"]
            events.append(body)
        elif fields.get("event") == "end":
            ended = True
    return events, ended


async def test_private_routes_need_the_owner(client: httpx.AsyncClient) -> None:
    for method, path in (
        ("GET", "/api/projects"),
        ("GET", "/api/experiments"),
        ("GET", "/api/experiments/exp_1/events"),
        ("POST", "/api/experiments/exp_1/run"),
        ("POST", "/api/experiments/exp_1/cancel"),
        ("POST", "/api/experiments/exp_1/export"),
    ):
        answer = await client.request(method, path, json={} if method == "POST" else None)
        assert answer.status_code == 401, path
    wrong = await client.post("/api/session", json={"passphrase": "not the passphrase"})
    assert wrong.status_code == 401
    assert (await client.get("/api/demo/latest")).status_code == 404
    assert (await client.get("/health")).json() == {"status": "ok", "mode": "fake"}


async def test_the_owner_flow_over_http(lab: Lab, client: httpx.AsyncClient) -> None:
    assert (await client.post("/api/session", json={"passphrase": PHRASE})).status_code == 200
    project = await client.post(
        "/api/projects",
        json={"repo_owner": "acme", "repo_name": "lastdrop", "allowed_revision": COMMIT},
    )
    assert project.status_code == 201
    project_id = project.json()["project_id"]
    issue = await client.post(f"/api/projects/{project_id}/issue-import", json={"issue_number": 7})
    assert issue.json()["number"] == 7
    plan = await client.post(
        "/api/experiments/plan",
        json={"project_id": project_id, "goal": "Stop overselling", "issue_number": 7},
    )
    assert plan.status_code == 201
    base = f"/api/experiments/{plan.json()['spec']['experiment_id']}"

    early = await client.post(f"{base}/run", json={"idempotency_key": "key-00000001"})
    assert (early.status_code, early.json()["code"]) == (409, "wrong_state")
    bad = await client.post(f"{base}/approve", json={"spec_sha256": "0" * 64})
    assert (bad.status_code, bad.json()["code"]) == (409, "digest_mismatch")
    digest = (await client.get(f"{base}/digest")).json()["spec_sha256"]
    assert (await client.post(f"{base}/approve", json={"spec_sha256": digest})).status_code == 200
    started = await client.post(f"{base}/run", json={"idempotency_key": "key-00000001"})
    assert started.status_code == 202

    async with asyncio.timeout(15):
        live = await client.get(f"{base}/events")
    events, ended = parse(live.text)
    assert ended
    assert [e["seq"] for e in events] == list(range(1, len(events) + 1))
    assert events[-1]["data"]["state"] == "completed"

    middle = len(events) // 2
    resumed = await client.get(f"{base}/events", headers={"Last-Event-ID": str(middle)})
    tail, ended = parse(resumed.text)
    assert ended and tail == events[middle:]
    assert parse((await client.get(f"{base}/events?after={len(events)}")).text) == ([], True)

    view = m.ExperimentView.model_validate((await client.get(base)).json())
    assert view.decision and view.decision.recommended_candidate == "conditional-stock-update"
    patch = next(a for a in view.artifacts if a.kind == "patch")
    download = await client.get(f"{base}/artifacts/{patch.artifact_id}")
    assert hashlib.sha256(download.content).hexdigest() == patch.sha256
    assert download.headers["content-type"] == "application/octet-stream"
    found = await client.get(
        "/api/memory/search", params={"project_id": project_id, "q": "concurrent race"}
    )
    assert found.json()[0]["match_type"] == "structured"
    assert (await client.post(f"{base}/export")).json()["code"] == "export_unavailable"

    experiment_id = view.spec.experiment_id
    await lab.engine.publish_demo(experiment_id, "b" * 40, confirm=True, allow_fake=True)
    async with httpx.AsyncClient(transport=client._transport, base_url="http://test") as anyone:
        demo = await anyone.get("/api/demo/latest")
        assert demo.status_code == 200
        assert demo.json()["is_replay"] is True
        assert (await anyone.get(base)).status_code == 401


async def test_cancel_over_http_ends_the_stream(lab: Lab, client: httpx.AsyncClient) -> None:
    await client.post("/api/session", json={"passphrase": PHRASE})
    experiment_id = await lab.approved()
    lab.lifecycle.hang_on = "fork:candidate"
    base = f"/api/experiments/{experiment_id}"
    await client.post(f"{base}/run", json={"idempotency_key": "key-00000001"})
    stream = asyncio.create_task(client.get(f"{base}/events"))
    await lab.lifecycle.reached.wait()
    answer = await client.post(f"{base}/cancel")
    assert answer.status_code == 202 and answer.json()["cancel_requested"] is True
    events, ended = parse((await asyncio.wait_for(stream, 10)).text)
    assert ended and events[-1]["data"]["state"] == "cancelled"
    assert lab.lifecycle.live == {}
