"""What a visitor can do with the one public route that stores something."""

from __future__ import annotations

import hashlib
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from lastfix.api.app import create_app
from lastfix.contracts import models as m
from lastfix.security.auth import WRONG_INVITES, WRONG_INVITES_WINDOW_S, InviteGate, OwnerAuth

from tests.unit.test_orchestrator_support import Lab

PHRASE, INVITE = "correct horse battery", "golden-ticket"
HEADERS = {"x-lastfix-request": "1"}
TEXT = "Queue the buyers in one table and sell to them in order."


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.fixture
async def lab(tmp_path: Path) -> AsyncIterator[Lab]:
    lab = Lab(tmp_path)
    await lab.engine.start()
    yield lab
    await lab.engine.close()


def connect(lab: Lab, gate: InviteGate | None) -> httpx.AsyncClient:
    app = create_app(lab.engine, OwnerAuth(sha(PHRASE)), invites=gate, secure_cookies=False)
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test", headers=HEADERS
    )


@pytest.fixture
async def client(lab: Lab) -> AsyncIterator[httpx.AsyncClient]:
    async with connect(lab, InviteGate(sha(INVITE))) as client:
        yield client


async def send(client: httpx.AsyncClient, **more: Any) -> tuple[int, dict[str, Any]]:
    answer = await client.post("/api/challenges", json={"text": TEXT, "invite": INVITE, **more})
    return answer.status_code, answer.json()


async def test_a_challenge_only_waits(lab: Lab, client: httpx.AsyncClient) -> None:
    status, body = await send(client, name=" Ada\u202e\n Lovelace ", text=f"  {TEXT}\n\x07 ")
    assert status == 201
    challenge = m.Challenge.model_validate(body)
    assert (challenge.text, challenge.name) == (TEXT, "Ada Lovelace")
    assert (challenge.state, challenge.experiment_id) == ("waiting", None)
    assert INVITE not in str(body)
    assert lab.model.asked == [] and lab.agent.tasks == [] and lab.lifecycle.calls == []
    assert lab.engine.store.experiment_ids() == []


async def test_every_refusal_has_its_code(lab: Lab, client: httpx.AsyncClient) -> None:
    async with connect(lab, None) as closed:
        assert (await send(closed))[0] == 404
        assert (await send(closed))[1]["code"] == "challenges_closed"
    status, body = await send(client, invite="not-the-code")
    assert (status, body["code"]) == (403, "invite")
    for wrong in (
        {"text": "too short"},
        {"text": "short" + " " * 40},
        {"text": "x" * 401},
        {"name": ""},
        {"name": "n" * 41},
        {"invite": "short"},
        {"state": "planned"},
    ):
        assert (await send(client, **wrong))[0] == 422, wrong
    for _ in range(5):
        assert (await send(client))[0] == 201
    status, body = await send(client)
    assert (status, body["code"]) == (429, "challenges_full")
    del client.headers["x-lastfix-request"]
    assert (await send(client))[1]["code"] == "csrf"


async def test_guessing_pauses_the_form_and_never_the_owner(client: httpx.AsyncClient) -> None:
    for number in range(WRONG_INVITES):
        assert (await send(client, invite=f"guess-{number:04}"))[0] == 403
    for code in ("one-more-guess", INVITE):
        status, body = await send(client, invite=code)
        assert (status, body["code"]) == (429, "invite_paused"), "it does not say who was right"
    assert (await client.post("/api/session", json={"passphrase": PHRASE})).status_code == 200
    assert (await client.get("/api/challenges")).json() == []
    assert (await send(client))[0] == 201


def test_the_pause_ends(monkeypatch: pytest.MonkeyPatch) -> None:
    now = 1_000.0
    monkeypatch.setattr("lastfix.security.auth.time.monotonic", lambda: now)
    gate = InviteGate(sha(INVITE).upper())
    for _ in range(WRONG_INVITES):
        assert not gate.admits("wrong-code")
    now += WRONG_INVITES_WINDOW_S + 1
    assert gate.admits(INVITE)
    assert not InviteGate(None).admits(INVITE)


async def test_the_owner_reads_declines_and_plans(lab: Lab, client: httpx.AsyncClient) -> None:
    await lab.finished()
    first, second = (await send(client))[1], (await send(client, name="Ada"))[1]
    base = "/api/challenges"
    for method, path in (
        ("GET", base),
        ("GET", "/api/title/live"),
        ("POST", f"{base}/{first['challenge_id']}/decline"),
        ("POST", f"{base}/{first['challenge_id']}/plan"),
    ):
        assert (await client.request(method, path)).status_code == 401
    await client.post("/api/session", json={"passphrase": PHRASE})
    assert (await client.get(base)).json() == [second, first]
    declined = await client.post(f"{base}/{first['challenge_id']}/decline")
    assert declined.json() == {**first, "state": "declined"}
    project = (await client.get("/api/projects")).json()[0]["project_id"]
    planned = await client.post(
        f"{base}/{second['challenge_id']}/plan",
        json={"project_id": project, "budget": {"max_candidates": 2}},
    )
    assert planned.status_code == 201
    view = m.ExperimentView.model_validate(planned.json())
    assert view.state is m.ExperimentState.APPROVAL_REQUIRED
    assert len(view.spec.hypotheses) == 2
    again = await client.post(f"{base}/{second['challenge_id']}/plan", json={"project_id": project})
    assert (again.status_code, again.json()["code"]) == (409, "wrong_state")


async def test_the_public_title_is_only_what_was_published(
    lab: Lab, client: httpx.AsyncClient
) -> None:
    await lab.finished()
    missing = await client.get("/api/title")
    assert (missing.status_code, missing.json()["code"]) == (404, "no_title")
    await lab.engine.publish_title(confirm=True, allow_fake=True)
    published = (await client.get("/api/title")).json()
    assert set(published) == {"champion", "bouts", "graves"}
    assert published["champion"]["candidate_id"] == "conditional-stock-update"
    await client.post("/api/session", json={"passphrase": PHRASE})
    assert (await client.get("/api/title/live")).json() == published
