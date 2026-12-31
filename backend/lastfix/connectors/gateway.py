from __future__ import annotations

import asyncio
import json
import os
import re
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote, urlsplit

import httpx

from ..contracts.interfaces import EngineError
from ..contracts.models import ConnectionState, ConnectorEvidence
from ..security.hashing import sha256_bytes
from ..security.redact import redact
from ..workers.process import run_process

Provider = Literal["github", "box", "pinecone", "deepgram", "model"]
Match = Literal["connected", "restricted", "available", "none", "unreachable"]
Record = Callable[[ConnectorEvidence], None]
Sleep = Callable[[float], Awaitable[None]]

GATEWAYS = frozenset({("http", "sprite.internal"), ("https", "api.sprites.dev")})
RETRIED = frozenset({429, 503})
RETRIED_READS = RETRIED | {500, 502, 504}
ANSWERED = frozenset({404, 409, 410, 422, 429})
ATTEMPTS = 3
MAX_RETRY_WAIT_S = 10.0
# The gateway renews a provider's sign-in by itself, which users saw take 55 to 80 seconds. Until
# then nothing reaches the provider, so an upload can be repeated as well.
RENEWING = (b"oauth_unreachable", b"connection_refresh_in_progress")
RENEWAL_WAITS_S = (5.0, 15.0, 30.0, 40.0)
CREDENTIAL_HEADERS = frozenset(
    {"authorization", "proxy-authorization", "cookie", "api-key", "x-api-key", "x-goog-api-key"}
)
_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{0,62}$")
_PATH = re.compile(r"^[A-Za-z0-9._~%@:-]+(?:/[A-Za-z0-9._~%@:-]+)*$")
_RESOURCE = re.compile(r"[^A-Za-z0-9 ._:#/@-]+")
_PROVIDER_CODE = re.compile(r"^[A-Za-z_]{1,60}$")


class ConnectorError(EngineError):
    """Its message is safe to show. It never holds provider text, addresses or headers."""

    def __init__(
        self,
        code: str,
        message: str,
        status: int = 502,
        *,
        http_status: int | None = None,
        provider_code: str | None = None,
    ) -> None:
        super().__init__(code, message, status)
        self.http_status = http_status
        self.provider_code = provider_code


@dataclass(frozen=True, slots=True)
class Discovery:
    """What `sprite-env connectors find` said. Only `connected` has a base URL."""

    name: str
    match: Match
    state: ConnectionState
    detail: str
    base_url: str | None = None
    manage_url: str | None = None
    next_step: str | None = None
    usage_snippet: str | None = None


def check_gateway_url(url: str) -> str:
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as exc:
        raise ConnectorError("gateway_refused", "The gateway address is malformed.") from exc
    known = (parts.scheme, parts.hostname) in GATEWAYS
    plain = not (parts.username or parts.password or parts.query or parts.fragment or port)
    path = parts.path.strip("/")
    inside = path.startswith("v1/gateway/") and _PATH.match(path) and ".." not in path
    if not (known and plain and inside):
        raise ConnectorError(
            "gateway_refused", "The connector address is not a Fly.io connector gateway."
        )
    return f"{parts.scheme}://{parts.hostname}/{path}"


def _short(value: Any, limit: int = 200) -> str | None:
    if value is None or value == "":
        return None
    text = value if isinstance(value, str) else json.dumps(value)
    return " ".join(redact(text).split())[:limit]


def _dashboard_url(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    parts = urlsplit(value)
    host = parts.hostname or ""
    if parts.scheme == "https" and (host == "fly.io" or host.endswith((".fly.io", ".sprites.dev"))):
        return value[:500]
    return None


def parse_discovery(name: str, raw: bytes) -> Discovery:
    """The documented fields only. Anything unexpected is a failure, not a guess."""

    def broken(detail: str) -> Discovery:
        return Discovery(name, "unreachable", ConnectionState.FAILED, detail)

    try:
        answer: Any = json.loads(raw)
    except (ValueError, RecursionError):
        return broken("The connector lookup did not return complete JSON.")
    if not isinstance(answer, dict):
        return broken("The connector lookup answered in an unknown format.")
    match = answer.get("match")
    connector = answer.get("connector")
    connector = connector if isinstance(connector, dict) else {}
    next_step = _short(answer.get("next_step"), 800)
    if match == "connected":
        url = connector.get("gateway_base_url")
        if not isinstance(url, str):
            return broken("The connector is connected but has no gateway address.")
        try:
            base_url = check_gateway_url(url)
        except ConnectorError as exc:
            return broken(exc.message)
        slug = urlsplit(base_url).path.split("/")[3]
        if name not in re.split(r"[_.-]", slug.lower()):
            return broken("The lookup matched a connector of another provider.")
        return Discovery(
            name,
            "connected",
            ConnectionState.CONNECTED,
            "Connected. No call has been made yet.",
            base_url=base_url,
            manage_url=_dashboard_url(connector.get("manage_url")),
            next_step=next_step,
            usage_snippet=_short(connector.get("usage_snippet"), 2_000),
        )
    if match == "restricted":
        reason = _short(connector.get("access_reason") or answer.get("access_reason"), 120)
        return Discovery(
            name,
            "restricted",
            ConnectionState.RESTRICTED,
            "The connector exists, but its access policy does not admit this Sprite."
            + (f" Fly.io says: {reason}" if reason else ""),
            manage_url=_dashboard_url(connector.get("manage_url")),
            next_step=next_step,
        )
    if match == "available":
        return Discovery(
            name,
            "available",
            ConnectionState.NOT_CONFIGURED,
            "Not connected yet. The owner can add it in the Fly.io dashboard under Connectors.",
            next_step=next_step,
        )
    if match == "none":
        return Discovery(
            name,
            "none",
            ConnectionState.NOT_CONFIGURED,
            "Fly.io has no connector with this name.",
            next_step=next_step,
        )
    return broken("The connector lookup answered with an unknown status.")


class ConnectorFinder:
    """Asks the Sprite itself. A connected answer is kept for a minute, any other for less."""

    def __init__(
        self,
        executable: str = "sprite-env",
        *,
        timeout_s: float = 15,
        keep_s: float = 60,
        keep_failures_s: float = 10,
    ) -> None:
        self._executable = executable
        self._timeout_s = timeout_s
        self._keep_s = keep_s
        self._keep_failures_s = keep_failures_s
        self._known: dict[str, tuple[float, Discovery]] = {}
        self._lock = asyncio.Lock()

    async def find(self, name: str) -> Discovery:
        if not _NAME.match(name):
            raise ValueError("malformed connector name")
        async with self._lock:
            kept = self._known.get(name)
            if kept is not None and time.monotonic() < kept[0]:
                return kept[1]
            found = await self._ask(name)
            keep = self._keep_s if found.match == "connected" else self._keep_failures_s
            self._known[name] = (time.monotonic() + keep, found)
            return found

    def forget(self, name: str) -> None:
        self._known.pop(name, None)

    async def _ask(self, name: str) -> Discovery:
        home = {"HOME": os.environ["HOME"]} if "HOME" in os.environ else {}
        try:
            done = await run_process(
                [self._executable, "connectors", "find", name],
                cwd=Path("/"),
                env=home,
                timeout_s=self._timeout_s,
                max_output_bytes=200_000,
            )
        except FileNotFoundError:
            return Discovery(
                name,
                "unreachable",
                ConnectionState.NOT_CONFIGURED,
                "Connectors can only be used from inside a Fly.io Sprite.",
            )
        except OSError:
            return Discovery(
                name,
                "unreachable",
                ConnectionState.FAILED,
                "The connector lookup could not be started.",
            )
        if done.timed_out:
            detail = "The connector lookup took too long."
            return Discovery(name, "unreachable", ConnectionState.FAILED, detail)
        found = parse_discovery(name, done.stdout)
        if found.match == "connected" and done.exit_code != 0:
            detail = "The connector lookup ended with an error."
            return Discovery(name, "unreachable", ConnectionState.FAILED, detail)
        return found


@dataclass(frozen=True, slots=True)
class GatewayResponse:
    status: int
    body: bytes
    headers: httpx.Headers
    evidence: ConnectorEvidence

    def json_object(self) -> dict[str, Any]:
        try:
            value: Any = json.loads(self.body)
        except (ValueError, RecursionError) as exc:
            raise ConnectorError(
                "unreadable_answer", "The provider's answer was cut off or is not JSON."
            ) from exc
        if not isinstance(value, dict):
            raise ConnectorError("unreadable_answer", "The provider answered in an unknown format.")
        return value


def segment(value: str) -> str:
    """One path segment, so that an id can never change the route."""
    if value in {"", ".", ".."}:
        raise ValueError("malformed path segment")
    return quote(value, safe="")


def _retry_after(value: str | None, attempt: int) -> float:
    if value is None:
        return float(2**attempt)
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(value)
    except ValueError:
        return float(2**attempt)
    when = when if when.tzinfo else when.replace(tzinfo=UTC)
    return max(0.0, (when - datetime.now(UTC)).total_seconds())


def _failure(status: int, body: bytes) -> ConnectorError:
    text = body[:4_000].decode("utf-8", "replace").lower()
    provider_code = None
    try:
        value: Any = json.loads(body)
        found = value.get("code") if isinstance(value, dict) else None
        if isinstance(found, str) and _PROVIDER_CODE.match(found):
            provider_code = found
    except (ValueError, RecursionError):
        pass

    def error(code: str, message: str, answer: int = 502) -> ConnectorError:
        return ConnectorError(
            code, message, answer, http_status=status, provider_code=provider_code
        )

    if 300 <= status < 400:
        return error("redirect_refused", "The answer pointed to another address. It was not used.")
    if status == 401:
        return error(
            "connection_expired",
            "The connection was not accepted. Authorise it again in the Fly.io dashboard.",
        )
    if status == 403 and "sprite" in text and ("denies" in text or "policy" in text):
        return error(
            "connector_restricted", "The connector's access policy does not admit this Sprite."
        )
    if status == 403 and ("endpoint not allowed" in text or "not supported by" in text):
        return error("path_blocked", "The connector does not allow this kind of request.")
    if status == 403:
        return error("forbidden", "The provider refused the request. Check the granted access.")
    if status in {404, 410}:
        return error("not_found", "There is no such item, or this connection cannot see it.")
    if status == 409:
        return error("conflict", "The provider reported a conflict with something that exists.")
    if status == 413:
        return error("too_large", "The request is larger than the provider accepts.")
    if status == 429:
        return error("rate_limited", "The provider's rate limit was reached. Try again later.")
    if status >= 500:
        return error("provider_down", f"The provider answered HTTP {status}.")
    return error("request_refused", f"The provider answered HTTP {status}.")


class GatewayClient:
    """Calls one provider through the Sprite's connector gateway and records every attempt.

    A receipt says `sprites_gateway` only when the real network was used. Whoever passes a
    transport gets `test_double`, so a test cannot produce a receipt that looks real.
    """

    def __init__(
        self,
        provider: Provider,
        connector: str,
        finder: ConnectorFinder,
        record: Record,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout_s: float = 20,
        max_response_bytes: int = 2_000_000,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self.provider: Provider = provider
        self.connector = connector
        self.last: ConnectorEvidence | None = None
        self._finder = finder
        self._record = record
        self._transport = transport
        self._timeout_s = timeout_s
        self._max_response_bytes = max_response_bytes
        self._sleep = sleep

    async def discover(self) -> Discovery:
        found = await self._finder.find(self.connector)
        if found.match == "connected" and self.last is not None:
            status = self.last.status_code
            if status is not None and (status < 300 or status in ANSWERED):
                return replace(
                    found,
                    state=ConnectionState.TESTED,
                    detail=f"The provider answered. Last call: {self.last.operation}.",
                )
            return replace(
                found,
                state=ConnectionState.FAILED,
                detail=f"Last call failed: {self.last.operation}.",
            )
        return found

    async def request(
        self,
        method: Literal["GET", "POST"],
        path: str,
        *,
        operation: str,
        resource_id: str | None = None,
        params: Mapping[str, str] | None = None,
        headers: Mapping[str, str] | None = None,
        json_body: Any = None,
        content: bytes | None = None,
        form: Mapping[str, str] | None = None,
        file: tuple[str, bytes, str] | None = None,
        expect: Sequence[int] = (200,),
        idempotent: bool | None = None,
        max_bytes: int | None = None,
    ) -> GatewayResponse:
        """A write that is not `idempotent` is only repeated when the provider refused it unseen."""
        if not _PATH.match(path) or any(s in {".", ".."} for s in path.split("/")):
            raise ValueError("malformed gateway path")
        if any(h.lower() in CREDENTIAL_HEADERS for h in headers or {}):
            raise ValueError("credentials are added by the gateway, never by Last Fix Standing")
        found = await self._finder.find(self.connector)
        if found.base_url is None:
            raise ConnectorError("connector_unavailable", found.detail, 409)
        repeatable = method == "GET" if idempotent is None else idempotent
        limit = max_bytes or self._max_response_bytes
        renewals = iter(RENEWAL_WAITS_S)
        attempt = 0
        while True:
            async with httpx.AsyncClient(
                transport=self._transport,
                timeout=self._timeout_s,
                follow_redirects=False,
                trust_env=False,
            ) as client:
                request = client.build_request(
                    method,
                    f"{found.base_url}/{path}",
                    params=dict(params) if params else None,
                    headers={"User-Agent": "lastfix", **(headers or {})},
                    json=json_body,
                    content=content,
                    data=dict(form) if form else None,
                    files={"file": file} if file else None,
                )
                status, body, answer_headers = await self._send(
                    client, request, limit, operation, resource_id
                )
            accepted = status in expect
            evidence = self._receipt(operation, resource_id, status, accepted, body)
            if accepted:
                return GatewayResponse(status, body, answer_headers, evidence)
            if status >= 500 and any(mark in body[:2_000] for mark in RENEWING):
                if (pause := next(renewals, None)) is not None:
                    await self._sleep(pause)
                    continue
                raise ConnectorError(
                    "sign_in_not_renewed",
                    "Fly.io could not renew the connection's sign-in. Try again in a few minutes, "
                    "then connect it again in the Fly.io dashboard.",
                    http_status=status,
                )
            wait = _retry_after(answer_headers.get("retry-after"), attempt)
            again = status == 429 or (
                repeatable and status in (RETRIED_READS if method == "GET" else RETRIED)
            )
            if again and attempt + 1 < ATTEMPTS and wait <= MAX_RETRY_WAIT_S:
                await self._sleep(wait)
                attempt += 1
                continue
            if status in {401, 403}:
                self._finder.forget(self.connector)
            raise _failure(status, body)

    async def _send(
        self,
        client: httpx.AsyncClient,
        request: httpx.Request,
        limit: int,
        operation: str,
        resource_id: str | None,
    ) -> tuple[int, bytes, httpx.Headers]:
        status: int | None = None
        try:
            async with asyncio.timeout(self._timeout_s):
                response = await client.send(request, stream=True)
                status = response.status_code
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body += chunk
                    if len(body) > limit:
                        self._receipt(operation, resource_id, status, False, None)
                        raise ConnectorError(
                            "answer_too_large", "The provider's answer is larger than allowed."
                        )
                return status, bytes(body), response.headers
        except TimeoutError as exc:
            self._receipt(operation, resource_id, status, False, None)
            raise ConnectorError("timeout", "The provider did not answer in time.", 504) from exc
        except httpx.HTTPError as exc:
            self._receipt(operation, resource_id, status, False, None)
            raise ConnectorError(
                "gateway_unreachable", f"The gateway call failed ({type(exc).__name__})."
            ) from exc

    def _receipt(
        self,
        operation: str,
        resource_id: str | None,
        status: int | None,
        ok: bool,
        body: bytes | None,
    ) -> ConnectorEvidence:
        clean = _RESOURCE.sub("", redact(resource_id))[:160] if resource_id else None
        evidence = ConnectorEvidence(
            provider=self.provider,
            operation=operation,
            status_code=status,
            outcome="ok" if ok else "error",
            resource_id=clean,
            response_sha256=sha256_bytes(body) if body is not None else None,
            via="sprites_gateway" if self._transport is None else "test_double",
        )
        self.last = evidence
        self._record(evidence)
        return evidence
