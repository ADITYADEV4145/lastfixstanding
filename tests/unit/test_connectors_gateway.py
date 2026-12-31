from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from lastfix.connectors.gateway import (
    ConnectorError,
    ConnectorFinder,
    GatewayClient,
    check_gateway_url,
    parse_discovery,
    segment,
)
from lastfix.contracts.models import ConnectionState
from test_connectors_support import Bench, connected, gateway_url, mock_sprite_env, replies


async def test_only_connected_gives_an_address(tmp_path: Path) -> None:
    program = mock_sprite_env(
        tmp_path,
        {
            "github": connected("github"),
            "box": {
                "match": "restricted",
                "access_reason": "name prefix does not match",
                "connector": {"manage_url": "https://fly.io/dashboard/mock/connectors/1"},
            },
            "pinecone": {"match": "available", "next_step": "Open the setup link"},
        },
    )
    finder = ConnectorFinder(program)
    github = await finder.find("github")
    assert (github.match, github.base_url) == ("connected", gateway_url("github"))
    box = await finder.find("box")
    assert (box.state, box.base_url) == (ConnectionState.RESTRICTED, None)
    assert "does not admit this Sprite" in box.detail and "name prefix" in box.detail
    assert box.manage_url == "https://fly.io/dashboard/mock/connectors/1"
    pinecone = await finder.find("pinecone")
    assert (pinecone.match, pinecone.state) == ("available", ConnectionState.NOT_CONFIGURED)
    assert (await finder.find("deepgram")).match == "none"
    with pytest.raises(ValueError):
        await finder.find("github; rm -rf /")


@pytest.mark.parametrize(
    "raw",
    [
        '{"match": "connected", "connector": {"gateway_ba',
        "[]",
        '{"match": "yes"}',
        '{"match": "connected"}',
        json.dumps(
            connected("github", gateway_base_url="https://evil.example/v1/gateway/github/1")
        ),
        json.dumps(
            connected("github", gateway_base_url="http://api.sprites.dev/v1/gateway/github/1")
        ),
        json.dumps(connected("github", gateway_base_url=gateway_url("dropbox"))),
        json.dumps(
            connected("github", gateway_base_url="http://a:b@sprite.internal/v1/gateway/github/1")
        ),
        json.dumps(
            connected("github", gateway_base_url="http://sprite.internal/v1/other/github/1")
        ),
        json.dumps(connected("github", gateway_base_url=gateway_url("github") + "?key=1")),
    ],
)
def test_strange_lookups_are_failures(raw: str) -> None:
    found = parse_discovery("github", raw.encode())
    assert (found.state, found.base_url) == (ConnectionState.FAILED, None)


def test_box_is_not_dropbox() -> None:
    answer = json.dumps(connected("box", gateway_base_url=gateway_url("dropbox"))).encode()
    assert parse_discovery("box", answer).base_url is None


async def test_outside_a_sprite(tmp_path: Path) -> None:
    found = await ConnectorFinder(str(tmp_path / "missing")).find("github")
    assert found.state is ConnectionState.NOT_CONFIGURED
    assert "inside a Fly.io Sprite" in found.detail


async def test_a_slow_lookup_is_stopped(tmp_path: Path) -> None:
    program = tmp_path / "slow"
    program.write_text("#!/bin/sh\nsleep 30\n")
    program.chmod(0o755)
    found = await ConnectorFinder(str(program), timeout_s=0.3).find("github")
    assert (found.state, found.detail) == (
        ConnectionState.FAILED,
        "The connector lookup took too long.",
    )


async def test_a_call_leaves_a_receipt(tmp_path: Path) -> None:
    body = b'{"ok": true}'
    bench = Bench(tmp_path, "github", replies(httpx.Response(200, content=body)))
    assert (await bench.client.discover()).state is ConnectionState.CONNECTED
    answer = await bench.client.request(
        "GET", "repos/a/b", operation="read repository", resource_id="a/b?token=x\x00"
    )
    assert answer.json_object() == {"ok": True}
    assert bench.mock.requests[0].url == gateway_url("github") + "/repos/a/b"
    [receipt] = bench.receipts
    assert receipt == answer.evidence
    assert (receipt.status_code, receipt.outcome, receipt.via) == (200, "ok", "test_double")
    assert receipt.response_sha256 == hashlib.sha256(body).hexdigest()
    assert receipt.resource_id == "a/btokenx"
    assert (await bench.client.discover()).state is ConnectionState.TESTED


async def test_netrc_and_proxies_are_not_used(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    netrc = tmp_path / "netrc"
    netrc.write_text("machine sprite.internal login someone password mock-only\n")
    monkeypatch.setenv("NETRC", str(netrc))
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    bench = Bench(tmp_path, "github", replies(httpx.Response(200, json={})))
    await bench.client.request("GET", "user", operation="read")
    assert "authorization" not in bench.mock.requests[0].headers


@pytest.mark.parametrize("header", ["Authorization", "api-key", "X-Api-Key", "Cookie"])
async def test_credentials_cannot_be_sent(tmp_path: Path, header: str) -> None:
    bench = Bench(tmp_path, "github", replies(httpx.Response(200)))
    with pytest.raises(ValueError, match="added by the gateway"):
        await bench.client.request("GET", "user", operation="read", headers={header: "x"})
    assert bench.mock.requests == [] and bench.receipts == []


@pytest.mark.parametrize(
    "path", ["/user", "a/../b", "a//b", "a?b=c", "http://x/y", "", "a#b", "a b"]
)
async def test_paths_stay_inside_the_connector(tmp_path: Path, path: str) -> None:
    bench = Bench(tmp_path, "github", replies(httpx.Response(200)))
    with pytest.raises(ValueError, match="malformed"):
        await bench.client.request("GET", path, operation="read")


def test_segments() -> None:
    assert segment("a/../b?c") == "a%2F..%2Fb%3Fc"
    with pytest.raises(ValueError):
        segment("..")


@pytest.mark.parametrize(
    ("status", "body", "code"),
    [
        (302, "", "redirect_refused"),
        (401, "", "connection_expired"),
        (403, "This connector denies all sprites by default", "connector_restricted"),
        (403, "endpoint not allowed", "path_blocked"),
        (403, "endpoint is not supported by the Box connector", "path_blocked"),
        (403, '{"message": "secret-looking provider text"}', "forbidden"),
        (404, "", "not_found"),
        (409, "", "conflict"),
        (429, "", "rate_limited"),
        (500, "", "provider_down"),
        (418, "", "request_refused"),
    ],
)
async def test_failures_are_named_and_safe(
    tmp_path: Path, status: int, body: str, code: str
) -> None:
    where = {"Location": "https://evil.example/steal"} if status == 302 else {}
    bench = Bench(tmp_path, "github", replies(httpx.Response(status, text=body, headers=where)))
    with pytest.raises(ConnectorError) as caught:
        await bench.client.request("GET", "user", operation="read")
    assert caught.value.code == code
    assert caught.value.http_status == status
    assert "secret" not in caught.value.message and "evil" not in caught.value.message
    assert {r.outcome for r in bench.receipts} == {"error"}
    assert {str(r.url.host) for r in bench.mock.requests} == {"sprite.internal"}
    state = (await bench.client.discover()).state
    answered = status in {404, 409, 429}
    assert state is (ConnectionState.TESTED if answered else ConnectionState.FAILED)


async def test_waiting_as_told(tmp_path: Path) -> None:
    bench = Bench(
        tmp_path,
        "github",
        replies(
            httpx.Response(429, headers={"Retry-After": "3"}),
            httpx.Response(503, headers={"Retry-After": "nonsense"}),
            httpx.Response(200, json={}),
        ),
    )
    await bench.client.request("GET", "user", operation="read")
    assert bench.waits == [3.0, 2.0]
    assert [r.status_code for r in bench.receipts] == [429, 503, 200]


async def test_retries_are_bounded(tmp_path: Path) -> None:
    bench = Bench(tmp_path, "github", replies(httpx.Response(503, headers={"Retry-After": "0"})))
    with pytest.raises(ConnectorError, match="HTTP 503"):
        await bench.client.request("GET", "user", operation="read")
    assert len(bench.mock.requests) == 3

    slow = Bench(tmp_path, "github", replies(httpx.Response(429, headers={"Retry-After": "3600"})))
    with pytest.raises(ConnectorError, match="rate limit"):
        await slow.client.request("GET", "user", operation="read")
    assert (len(slow.mock.requests), slow.waits) == (1, [])


async def test_a_read_survives_a_short_outage(tmp_path: Path) -> None:
    bench = Bench(tmp_path, "box", replies(httpx.Response(500), httpx.Response(200, json={})))
    await bench.client.request("GET", "2.0/files/1", operation="read")
    assert [r.status_code for r in bench.receipts] == [500, 200]


async def test_an_upload_waits_while_the_sign_in_is_renewed(tmp_path: Path) -> None:
    busy = httpx.Response(500, json={"error": "gateway error: :oauth_unreachable"})
    bench = Bench(tmp_path, "box", replies(busy, busy, busy, httpx.Response(201, json={})))
    await bench.client.request("POST", "upload/files/content", operation="upload", expect=(201,))
    assert bench.waits == [5, 15, 30]
    stuck = Bench(tmp_path, "box", replies(*[busy] * 5))
    with pytest.raises(ConnectorError, match="could not renew"):
        await stuck.client.request("GET", "2.0/files/1", operation="read")


async def test_a_write_is_not_repeated_after_503(tmp_path: Path) -> None:
    bench = Bench(tmp_path, "box", replies(httpx.Response(503)))
    with pytest.raises(ConnectorError):
        await bench.client.request("POST", "2.0/folders", operation="create", json_body={})
    assert len(bench.mock.requests) == 1


async def test_truncated_json(tmp_path: Path) -> None:
    bench = Bench(tmp_path, "github", replies(httpx.Response(200, text='{"number": 1, "ti')))
    answer = await bench.client.request("GET", "user", operation="read")
    with pytest.raises(ConnectorError) as caught:
        answer.json_object()
    assert caught.value.code == "unreadable_answer"


async def test_oversize_answers_are_dropped(tmp_path: Path) -> None:
    bench = Bench(
        tmp_path, "github", replies(httpx.Response(200, content=b"x" * 101)), max_response_bytes=100
    )
    with pytest.raises(ConnectorError) as caught:
        await bench.client.request("GET", "user", operation="read")
    assert caught.value.code == "answer_too_large"
    [receipt] = bench.receipts
    assert (receipt.outcome, receipt.response_sha256) == ("error", None)


async def test_network_failure(tmp_path: Path) -> None:
    def broken(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route to 10.0.0.1", request=request)

    bench = Bench(tmp_path, "github", broken)
    with pytest.raises(ConnectorError) as caught:
        await bench.client.request("GET", "user", operation="read")
    assert caught.value.code == "gateway_unreachable" and "10.0" not in caught.value.message
    assert bench.receipts[0].status_code is None


async def test_a_restricted_connector_makes_no_call(tmp_path: Path) -> None:
    bench = Bench(tmp_path, "github", replies(httpx.Response(200)))
    restricted: dict[str, Any] = {"match": "restricted"}
    client = GatewayClient(
        "github",
        "github",
        ConnectorFinder(mock_sprite_env(tmp_path, {"github": restricted})),
        bench.receipts.append,
        transport=bench.mock.transport,
    )
    with pytest.raises(ConnectorError, match="access policy") as caught:
        await client.request("GET", "user", operation="read")
    assert (caught.value.status, bench.mock.requests, bench.receipts) == (409, [], [])


def test_a_real_receipt_needs_the_real_network(tmp_path: Path) -> None:
    finder = ConnectorFinder(str(tmp_path / "none"))
    client = GatewayClient("github", "github", finder, lambda _: None)
    assert client._receipt("x", None, 200, True, b"").via == "sprites_gateway"


def test_gateway_addresses() -> None:
    good = "https://api.sprites.dev/v1/gateway/box/abc"
    assert check_gateway_url(good + "/") == good
    for bad in (
        "http://sprite.internal:99999/v1/gateway/a/b",
        "ftp://sprite.internal/v1/gateway/a",
    ):
        with pytest.raises(ConnectorError):
            check_gateway_url(bad)
