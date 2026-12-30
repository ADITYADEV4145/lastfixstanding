"""What an anonymous visitor and another web site can do to the API."""

from __future__ import annotations

import asyncio
import hashlib
import re
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
from forkcast.api.app import create_app
from forkcast.security.auth import OwnerAuth

from tests.unit.test_orchestrator_support import Lab

PHRASE = "correct horse battery"
HEADERS = {"x-forkcast-request": "1"}
PUBLIC = {
    ("get", "/health"),
    ("get", "/api/capabilities"),
    ("get", "/api/demo/latest"),
    ("get", "/api/session"),
    ("post", "/api/session"),
    ("delete", "/api/session"),
}


@pytest.fixture
async def lab(tmp_path: Path) -> AsyncIterator[Lab]:
    lab = Lab(tmp_path)
    await lab.engine.start()
    yield lab
    await lab.engine.close()


@pytest.fixture
async def client(lab: Lab, tmp_path: Path) -> AsyncIterator[httpx.AsyncClient]:
    pages = tmp_path / "pages"
    pages.mkdir()
    (pages / "index.html").write_text("home")
    (tmp_path / "private.txt").write_text("private")
    auth = OwnerAuth(hashlib.sha256(PHRASE.encode()).hexdigest())
    app = create_app(lab.engine, auth, web_dir=pages)
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(
        transport=transport, base_url="https://test", headers=HEADERS
    ) as client:
        yield client


async def sign_in(client: httpx.AsyncClient) -> httpx.Response:
    return await client.post("/api/session", json={"passphrase": PHRASE})


async def test_every_route_outside_the_public_list_needs_the_owner(
    client: httpx.AsyncClient,
) -> None:
    paths = (await client.get("/api/openapi.json")).json()["paths"]
    routes = {(method, path) for path, methods in paths.items() for method in methods}
    assert routes >= PUBLIC
    assert len(routes - PUBLIC) >= 18
    for method, path in routes - PUBLIC:
        url = re.sub(r"\{[^}]+\}", "exp_0000000000000000", path)
        query = {"project_id": "x", "q": "abcd"} if "memory" in path else None
        answer = await client.request(method, url, params=query)
        assert answer.status_code == 401, f"{method} {path}"


async def test_capabilities_give_a_visitor_no_details(client: httpx.AsyncClient) -> None:
    body = (await client.get("/api/capabilities")).json()
    assert body["can_execute"] is False
    assert {item["detail"] for item in body["items"]} <= {""}


async def test_a_form_on_another_site_cannot_sign_in_or_act(client: httpx.AsyncClient) -> None:
    del client.headers["x-forkcast-request"]
    assert (await sign_in(client)).status_code == 403
    assert (await client.post("/api/experiments/x/run")).status_code == 403
    assert (await client.delete("/api/session")).status_code == 403


async def test_the_session_cookie_is_new_closed_and_ends(client: httpx.AsyncClient) -> None:
    client.cookies.set("forkcast_session", "chosen-by-somebody-else", domain="test")
    answer = await sign_in(client)
    cookie = answer.headers["set-cookie"]
    for part in ("HttpOnly", "Secure", "SameSite=strict", "Path=/"):
        assert part in cookie
    assert "chosen-by-somebody-else" not in cookie
    token = cookie.split("=", 1)[1].split(";", 1)[0]
    client.cookies.clear()
    kept = {"cookie": f"forkcast_session={token}"}
    assert (await client.get("/api/projects", headers=kept)).status_code == 200
    await client.delete("/api/session", headers=kept)
    assert (await client.get("/api/projects", headers=kept)).status_code == 401


@pytest.mark.parametrize(
    "path",
    [
        "/../private.txt",
        "/%2e%2e/private.txt",
        "/..%2fprivate.txt",
        "/%2e%2e%2f%2e%2e%2fetc%2fpasswd",
        "/%2fetc%2fpasswd",
        "/..%5cprivate.txt",
    ],
)
async def test_static_files_stay_in_their_folder(client: httpx.AsyncClient, path: str) -> None:
    answer = await client.get(path)
    assert answer.status_code == 404
    assert "private" not in answer.text and "root:" not in answer.text


async def test_large_and_unmeasured_bodies_are_refused(client: httpx.AsyncClient) -> None:
    assert (await client.post("/api/session", content=b"x" * 70_000)).status_code == 413

    async def chunks() -> AsyncIterator[bytes]:
        yield b"{}"

    assert (await client.post("/api/session", content=chunks())).status_code == 411


@pytest.mark.xfail(
    strict=True, reason="api/app.py: resolve() raises on a null byte and stat() on a long name"
)
@pytest.mark.parametrize("path", ["/%00", "/" + "a" * 5_000])
async def test_an_odd_page_address_is_not_a_server_error(
    client: httpx.AsyncClient, path: str
) -> None:
    assert (await client.get(path)).status_code == 404


@pytest.mark.xfail(
    strict=True, reason="api/app.py: the 500 handler runs outside the middleware that adds them"
)
async def test_a_server_error_keeps_the_security_headers(
    client: httpx.AsyncClient, lab: Lab, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken() -> None:
        raise RuntimeError("secret detail")

    monkeypatch.setattr(lab.engine, "latest_demo", broken)
    answer = await client.get("/api/demo/latest")
    assert answer.status_code == 500
    assert "secret detail" not in answer.text
    assert "content-security-policy" in answer.headers


@pytest.mark.xfail(
    strict=True, reason="security/auth.py: ten wrong tries by anyone lock the owner out, repeatably"
)
async def test_a_stranger_cannot_lock_the_owner_out(client: httpx.AsyncClient) -> None:
    for _ in range(12):
        await client.post("/api/session", json={"passphrase": "wrong wrong wrong"})
    assert (await sign_in(client)).status_code == 200


@pytest.mark.xfail(
    strict=True, reason="api/app.py: the event stream checks the session only when it opens"
)
async def test_an_open_event_stream_ends_with_the_session(tmp_path: Path) -> None:
    lab = Lab(tmp_path / "lab")
    auth = OwnerAuth(hashlib.sha256(PHRASE.encode()).hexdigest())
    app = create_app(lab.engine, auth, secure_cookies=False)
    view = await lab.planned()
    token = auth.sign_in(PHRASE)
    sent: list[bytes] = []
    leave, seen = asyncio.Event(), asyncio.Event()
    asked = False

    async def receive() -> dict[str, object]:
        nonlocal asked
        if not asked:
            asked = True
            return {"type": "http.request", "body": b"", "more_body": False}
        await leave.wait()
        return {"type": "http.disconnect"}

    async def send(message: dict[str, object]) -> None:
        body = message.get("body")
        if isinstance(body, bytes):
            sent.append(body)
            if f"id: {view.last_event_seq}\n".encode() in body:
                seen.set()

    path = f"/api/experiments/{view.spec.experiment_id}/events"
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": [(b"cookie", f"forkcast_session={token}".encode())],
        "client": ("127.0.0.1", 1),
        "server": ("test", 80),
    }
    stream = asyncio.create_task(app(scope, receive, send))  # type: ignore[arg-type]
    try:
        async with asyncio.timeout(5):
            await seen.wait()
        auth.sign_out(token)
        before = len(sent)
        await lab.engine.cancel(view.spec.experiment_id)
        await asyncio.sleep(0.3)
        assert b"cancelled" not in b"".join(sent[before:])
    finally:
        leave.set()
        stream.cancel()
        await asyncio.gather(stream, return_exceptions=True)
        await lab.engine.close()
