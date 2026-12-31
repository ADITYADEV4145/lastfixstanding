from __future__ import annotations

import asyncio
import base64
import binascii
import ipaddress
import json
import logging
import time
from collections.abc import AsyncIterator, Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Self
from urllib.parse import quote, unquote, urlsplit

import httpx

from ..contracts.interfaces import (
    CapacityExceeded,
    ExecResult,
    LifecycleError,
    SandboxNotFound,
)
from ..security.redact import redact
from .errors import AccessDenied, ProviderBusy, RemoteFailure, StreamInterrupted

API_VERSION = "2026-12-01"
PUBLIC_API = "https://api.sprites.dev/v1"
MAX_EXEC_SECONDS = 600
MAX_EXEC_OUTPUT = 10_485_760
MAX_ARGUMENTS = 128
MAX_ARGUMENT_BYTES = 8_192

_CAPACITY = {
    "free_plan_limit",
    "org_limit_exceeded",
    "concurrent_sprite_limit_exceeded",
    "sprite_spend_limit_reached",
}
_BUSY = {
    "rate_limited",
    "sprite_creation_rate_limited",
    "concurrency_limited",
    "name_being_deleted",
    "storage_busy",
    "fork_source_busy",
    "control_plane_unavailable",
    "sprite_start_failed",
}
_REFUSED = _BUSY - {"control_plane_unavailable"}
_INTERRUPTED = {"exec_stream_lost", "operation_timeout"}

Json = dict[str, Any]

log = logging.getLogger("lastfix.sprites")

_NEXT_STEP = {
    "free_plan_limit": "The plan's number of Sprites is reached. See what exists with "
    "infrastructure/sprites_admin.py status, remove leftovers with teardown --keep-hub",
    "org_limit_exceeded": "The organization's number of Sprites is reached. Remove some",
    "concurrent_sprite_limit_exceeded": "Too many Sprites run at once. Stop or remove some",
    "sprite_spend_limit_reached": "The Sprite's monthly limit is reached and it is stopped. Raise "
    "it with: fly sprites spend-limit set NAME DOLLARS",
    "unauthorized": "The token is missing, expired or revoked. Make a new one",
    "sprite_name_prefix": "The token only covers names that begin with its prefix",
    "this token cannot choose": "A token with a name prefix may send only a name when it makes a "
    "Sprite",
    "covered by a grant or access policy": "A connector's name prefix covers this name, and a "
    "token with a name prefix may not make such a Sprite. Run infrastructure/sprites_admin.py "
    "setup with --hub-token org",
    "sprite_create_limit": "The token has made as many Sprites as it may. Make a new one",
    "forbidden": "The token does not allow this. docs/SPRITES_RUNBOOK.md says which one is needed",
    "sprite_action_not_allowed": "The token does not allow this action. Make a new one",
    "unsupported_on_sprites_2": "The Sprite or the API version is not the one this code is for",
    "checkpoint_pinned": "A fork of this checkpoint still exists. Delete the fork first",
    "exec_stream_lost": "The command may still have run",
    "rate_limited": "Fly.io asks for a slower pace. Wait a minute",
    "sprite_creation_rate_limited": "Ten Sprites a minute is the limit. Wait a minute",
}


@dataclass(frozen=True, slots=True)
class SpritesApiConfig:
    base_url: str = PUBLIC_API
    token: str | None = field(default=None, repr=False)
    api_version: str = API_VERSION
    attempts: int = 4
    max_retry_wait_s: float = 30.0
    stream_timeout_s: float = 180.0

    def __post_init__(self) -> None:
        url = urlsplit(self.base_url)
        if url.scheme not in {"http", "https"} or not url.hostname:
            raise ValueError("the Sprites base URL is not an http or https address")
        if self.token and url.scheme != "https" and not _is_loopback(url.hostname):
            raise ValueError("a token may only be sent over https")

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> Self:
        token = env.get("LASTFIX_SPRITES_TOKEN") or None
        token_file = env.get("LASTFIX_SPRITES_TOKEN_FILE")
        if token is None and token_file:
            try:
                token = Path(token_file).read_text().strip()
            except (OSError, UnicodeDecodeError) as error:
                raise ValueError(
                    f"LASTFIX_SPRITES_TOKEN_FILE cannot be read ({type(error).__name__})"
                ) from error
            if not token:
                raise ValueError("the file named in LASTFIX_SPRITES_TOKEN_FILE is empty")
        return cls(
            base_url=(env.get("LASTFIX_SPRITES_BASE_URL") or PUBLIC_API).rstrip("/"),
            token=token,
            api_version=env.get("LASTFIX_SPRITES_API_VERSION") or API_VERSION,
        )


class SpritesApi:
    """The documented Sprites 2 calls Last Fix Standing uses, with no idea of who owns what."""

    def __init__(self, config: SpritesApiConfig, http: httpx.AsyncClient | None = None) -> None:
        self.config = config
        # Told the kind of each call that worked and its seconds, for measuring.
        self.watch: Callable[[str, float], None] | None = None
        self._http = http or httpx.AsyncClient(timeout=httpx.Timeout(30.0))
        self._headers = {"Sprites-Api-Version": config.api_version}
        if config.token:
            self._headers["Authorization"] = f"Bearer {config.token}"

    async def close(self) -> None:
        await self._http.aclose()

    @contextmanager
    def _watched(self, method: str, path: str) -> Iterator[None]:
        started = time.monotonic()
        yield
        if self.watch is not None:
            self.watch(_kind_of_call(method, path), time.monotonic() - started)

    async def get(self, path: str, **params: str) -> Any:
        return (await self._send("GET", path, params=params, repeat=True, wants_json=True)).json()

    async def list_sprites(self, prefix: str) -> list[Json]:
        found: list[Json] = []
        params = {"max_results": "100", **({"prefix": prefix} if prefix else {})}
        for _ in range(50):
            page = await self.get("/sprites", **params)
            found += _items(page, "sprites", "name")
            token = page.get("next_continuation_token")
            if not page.get("has_more") or not token:
                return found
            params["continuation_token"] = token
        raise LifecycleError("the list of Sprites did not end")

    async def get_sprite(self, name: str) -> Json:
        return _object(await self.get(f"/sprites/{_seg(name)}"))

    async def create_sprite(self, body: Json) -> Json:
        """Fly.io answers once the Sprite runs, which may take longer than an ordinary call."""
        response = await self._send(
            "POST", "/sprites", body=body, wants_json=True, wait_s=self.config.stream_timeout_s
        )
        return _object(response.json())

    async def delete_sprite(self, name: str) -> None:
        await self._send("DELETE", f"/sprites/{_seg(name)}", repeat=True)

    async def set_labels(self, name: str, labels: Sequence[str]) -> Json:
        body = {"labels": list(labels)}
        path = f"/sprites/{_seg(name)}"
        response = await self._send("PUT", path, body=body, repeat=True, wants_json=True)
        return _object(response.json())

    async def set_network_policy(self, name: str, rules: Sequence[Mapping[str, Any]]) -> None:
        body = {"rules": [dict(r) for r in rules]}
        await self._send("POST", f"/sprites/{_seg(name)}/policy/network", body=body, repeat=True)

    async def get_network_policy(self, name: str) -> list[Json]:
        return _items(await self.get(f"/sprites/{_seg(name)}/policy/network"), "rules")

    async def put_service(self, name: str, service: str, definition: Json) -> None:
        path = f"/sprites/{_seg(name)}/services/{_seg(service)}"
        await self.run_stream("PUT", path, definition, until=None)

    async def write_file(self, name: str, path: str, data: bytes, mode: str = "0644") -> None:
        """The provider marks this call deprecated, and the file it leaves belongs to root."""
        await self._send(
            "PUT",
            f"/sprites/{_seg(name)}/fs/write",
            params={"path": path, "mode": mode},
            content=data,
            content_type="application/octet-stream",
            repeat=True,
        )

    async def stop_sprite(self, name: str) -> None:
        await self.run_stream(
            "POST",
            f"/sprites/{_seg(name)}/stop",
            {"cold": True, "force": True},
            until="sprite_stopped",
        )

    async def list_checkpoints(self, name: str) -> list[Json]:
        return _items(
            {"checkpoints": await self.get(f"/sprites/{_seg(name)}/checkpoints")}, "checkpoints"
        )

    async def create_checkpoint(self, name: str, checkpoint_id: str, comment: str) -> list[Json]:
        body = {"id": checkpoint_id, "comment": comment.encode()[:512].decode(errors="ignore")}
        return await self.run_stream("POST", f"/sprites/{_seg(name)}/checkpoint", body, until=None)

    async def fork_sprite(self, source: str, checkpoint_id: str, name: str) -> Json:
        """The answer describes the fork without its id, so it is looked up afterwards."""
        await self.run_stream(
            "POST",
            f"/sprites/{_seg(source)}/fork",
            {"id": checkpoint_id, "new_sprite_name": name, "ephemeral_disk": False},
            until="fork",
        )
        return await self.get_sprite(name)

    async def list_exec_sessions(self, name: str) -> list[Json]:
        return _items(await self.get(f"/sprites/{_seg(name)}/exec"), "sessions", "id")

    async def kill_exec_session(self, name: str, session_id: str) -> None:
        path = f"/sprites/{_seg(name)}/exec/{_seg(session_id)}/kill"
        await self._send("POST", path, body={"signal": "KILL"}, repeat=True)

    async def exec(
        self,
        name: str,
        argv: Sequence[str],
        *,
        cwd: str | None = None,
        env: Mapping[str, str] | None = None,
        user: str | None = None,
        timeout_s: float = 30,
        max_output_bytes: int = 1_048_576,
    ) -> ExecResult:
        argv = without_empty(argv)
        check_argv(argv)
        if timeout_s > MAX_EXEC_SECONDS:
            raise LifecycleError(f"a Sprite runs a command for {MAX_EXEC_SECONDS} s at most")
        body: Json = {
            "argv": list(argv),
            "timeout_ms": int(timeout_s * 1000),
            "max_output_bytes": min(max_output_bytes, MAX_EXEC_OUTPUT),
            "output_encoding": "base64",
            "stream": False,
        }
        if cwd:
            body["dir"] = cwd
        if env:
            body["env"] = dict(env)
        if user:
            body["user"] = user
        try:
            events = await self.run_stream(
                "POST", f"/sprites/{_seg(name)}/exec", body, until="exec", wait_s=timeout_s + 60
            )
        except RemoteFailure as error:
            if error.code != "exec_timeout":
                raise
            return ExecResult(124, b"", b"", timed_out=True)
        final = events[-1]
        status = final.get("exit_status")
        if not isinstance(status, int):
            raise StreamInterrupted("the command ended without an exit status")
        return ExecResult(
            status,
            _decode(final, "stdout"),
            _decode(final, "stderr"),
            truncated=bool(final.get("truncated")),
        )

    async def list_grants(self) -> list[Json]:
        found: list[Json] = []
        params = {"page_size": "100"}
        for _ in range(50):
            page = await self.get("/service-grants", **params)
            found += _items(page, "data", "id")
            pagination = page.get("pagination")
            token = pagination.get("next_page_token") if isinstance(pagination, dict) else None
            if not token:
                return found
            params["page_token"] = token
        raise LifecycleError("the list of grants did not end")

    async def create_grant(self, grant: Json) -> None:
        await self.run_stream("POST", "/service-grants", grant, until="service_grant")

    async def delete_grant(self, service: str, grant_id: str) -> None:
        path = f"/service-grants/{_seg(service)}/{_seg(grant_id)}"
        await self.run_stream("DELETE", path, None, until="service_grant_deleted")

    async def run_stream(
        self,
        method: str,
        path: str,
        body: Json | None,
        *,
        until: str | None,
        wait_s: float | None = None,
    ) -> list[Json]:
        """Sends once and reads the whole NDJSON answer.

        `until` names the event that means success. Without it the answer is lost, not
        finished, and the caller has to look at the real state.
        """
        with explained(method, path), self._watched(method, path):
            return await self._stream(method, path, body, until, wait_s)

    async def _stream(
        self, method: str, path: str, body: Json | None, until: str | None, wait_s: float | None
    ) -> list[Json]:
        timeout = httpx.Timeout(30.0, read=wait_s or self.config.stream_timeout_s)
        events: list[Json] = []
        for attempt in range(self.config.attempts):
            try:
                async with self._http.stream(
                    method, self._url(path), json=body, headers=self._headers, timeout=timeout
                ) as response:
                    if response.status_code >= 400:
                        await response.aread()
                        raise _http_error(response)
                    async for event in read_events(response):
                        events.append(event)
                break
            except ProviderBusy as error:
                if not error.refused or events or attempt + 1 == self.config.attempts:
                    raise
                await self._pause(attempt, error.retry_after_s)
            except httpx.ConnectError as error:
                raise ProviderBusy("the Sprites API cannot be reached", refused=True) from error
            except httpx.HTTPError as error:
                raise StreamInterrupted(
                    f"the answer was cut off ({type(error).__name__})"
                ) from None
        if until is not None and (not events or events[-1].get("type") != until):
            raise StreamInterrupted(f"the answer ended before its '{until}' event")
        return events

    async def _send(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, str] | None = None,
        body: Json | None = None,
        content: bytes | None = None,
        content_type: str | None = None,
        repeat: bool = False,
        wants_json: bool = False,
        wait_s: float = 30.0,
    ) -> httpx.Response:
        """`repeat` marks calls that are safe to send again after a lost connection."""
        request = self._http.build_request(
            method,
            self._url(path),
            params=params,
            json=body,
            content=content,
            headers=self._headers | ({"Content-Type": content_type} if content_type else {}),
            timeout=httpx.Timeout(30.0, read=wait_s),
        )
        with explained(method, path), self._watched(method, path):
            return await self._attempt(request, repeat, wants_json)

    async def _attempt(
        self, request: httpx.Request, repeat: bool, wants_json: bool
    ) -> httpx.Response:
        for attempt in range(self.config.attempts):
            last = attempt + 1 == self.config.attempts
            try:
                response = await self._http.send(request)
            except httpx.HTTPError as error:
                if repeat and not last:
                    await self._pause(attempt, None)
                    continue
                if repeat or isinstance(error, httpx.ConnectError):
                    raise ProviderBusy("the Sprites API cannot be reached") from error
                raise StreamInterrupted("the connection was lost before an answer") from error
            if response.status_code < 400:
                if not wants_json or _is_json(response):
                    return response
                # A proxy or an error page in between. The call itself may have worked.
                if not repeat or last:
                    raise StreamInterrupted("the answer is not JSON")
                await self._pause(attempt, None)
                continue
            failure = _http_error(response)
            if last or not isinstance(failure, ProviderBusy):
                raise failure
            if not repeat and not failure.refused:
                raise failure
            await self._pause(attempt, failure.retry_after_s)
        raise LifecycleError("the client allows no attempts")

    async def _pause(self, attempt: int, asked: float | None) -> None:
        wait = min(asked if asked is not None else 0.5 * 2**attempt, self.config.max_retry_wait_s)
        log.info("Fly.io was busy or out of reach, trying again in %.1f s", wait)
        await asyncio.sleep(wait)

    def _url(self, path: str) -> str:
        return f"{self.config.base_url.rstrip('/')}{path}"


def _kind_of_call(method: str, path: str) -> str:
    kinds = {
        "POST exec": "exec",
        "POST fork": "fork",
        "POST checkpoint": "checkpoint",
        "POST policy/network": "network_rules",
        "DELETE ": "delete",
    }
    parts = path.strip("/").split("/")
    if parts == ["sprites"]:
        return "create" if method == "POST" else "list"
    return kinds.get(f"{method} {'/'.join(parts[2:])}", "other")


def _doing(method: str, path: str) -> str:
    """What a request was for, in words and with the name of its Sprite."""
    parts = [unquote(p) for p in path.strip("/").split("/")]
    if parts[0] == "service-grants":
        return f"{method} of a service grant"
    if len(parts) < 2:
        return "making a Sprite" if method == "POST" else "listing Sprites"
    name, rest = parts[1], "/".join(parts[2:])
    known = {
        ("GET", ""): "looking at",
        ("DELETE", ""): "deleting",
        ("PUT", ""): "changing",
        ("POST", "exec"): "running a command on",
        ("GET", "exec"): "listing the commands of",
        ("POST", "fork"): "forking",
        ("POST", "checkpoint"): "saving a checkpoint of",
        ("GET", "checkpoints", "id"): "listing the checkpoints of",
        ("POST", "policy/network"): "setting the network rules of",
        ("GET", "policy/network"): "reading the network rules of",
        ("POST", "stop"): "stopping",
        ("PUT", "fs/write"): "writing a file on",
    }
    if doing := known.get((method, rest)):
        return f"{doing} {name}"
    return f"{method} {rest} on {name}"


@contextmanager
def explained(method: str, path: str) -> Iterator[None]:
    """Adds what was being done, to which Sprite, and what helps, to an error on its way out."""
    try:
        yield
    except LifecycleError as error:
        said = str(error)
        words = said.replace(":", " ").split()
        named = next(
            (c for c in _NEXT_STEP if c in words or f"({c}" in said or (" " in c and c in said)),
            None,
        )
        help_text = f". {_NEXT_STEP[named]}" if named else ""
        doing = _doing(method, path)
        error.args = (f"{doing[0].upper()}{doing[1:]} failed, {said.rstrip('. ')}{help_text}.",)
        raise


async def read_events(response: httpx.Response) -> AsyncIterator[Json]:
    """Yields NDJSON objects and raises on an error event, which arrives inside a 200."""
    async for line in response.aiter_lines():
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except ValueError:
            raise StreamInterrupted("the answer holds a broken line") from None
        if not isinstance(event, dict):
            raise StreamInterrupted("the answer holds a line that is not an object")
        if event.get("type") == "error":
            raise _named_error(*_error_fields(event), None)
        yield event


def check_argv(argv: Sequence[str]) -> None:
    if not argv or len(argv) > MAX_ARGUMENTS:
        raise LifecycleError(f"a command takes 1 to {MAX_ARGUMENTS} arguments")
    if any(len(a.encode()) > MAX_ARGUMENT_BYTES for a in argv):
        raise LifecycleError(
            f"an argument is longer than {MAX_ARGUMENT_BYTES} bytes, send it as stdin or a file"
        )


def without_empty(argv: Sequence[str]) -> list[str]:
    """The same command, written so that no argument is empty. Fly.io answers `invalid_argv` to one."""
    if all(argv):
        return list(argv)
    given = [a for a in argv if a]
    places = iter(range(1, len(given) + 1))
    words = [f'"${{{next(places)}}}"' if a else '""' for a in argv]
    return ["sh", "-c", f"exec {' '.join(words)}", "sh", *given]


def _error_fields(body: Any) -> tuple[str, str]:
    """The API has three error shapes: an error object, a flat message, and field errors."""
    if not isinstance(body, dict):
        return "unknown", ""
    error = body.get("error")
    if isinstance(error, dict):
        return str(error.get("code") or "unknown"), str(error.get("message") or "")
    if error is not None or "code" in body:
        code = body.get("code") or error or "unknown"
        return str(code), str(body.get("message") or error or "")
    if "errors" in body:
        return "invalid_request", json.dumps(body["errors"])
    return "unknown", str(body.get("detail") or body.get("title") or "")


def _http_error(response: httpx.Response) -> LifecycleError:
    code, message = "unknown", ""
    text = response.text.strip()
    for candidate in (text, text.splitlines()[-1] if text else ""):
        try:
            code, message = _error_fields(json.loads(candidate))
            break
        except ValueError:
            continue
    retry_after = _seconds(response.headers.get("retry-after"))
    error = _named_error(code, message, retry_after)
    if type(error) is not RemoteFailure:
        return error
    detail = redact(f"{code}: {message}", 500)
    status = response.status_code
    if status == 404:
        return SandboxNotFound(detail)
    if status in {401, 403}:
        return AccessDenied(detail)
    if status == 402:
        return CapacityExceeded(detail)
    if status == 429 or status >= 500:
        return ProviderBusy(detail, retry_after, refused=status == 429)
    return error


def _named_error(code: str, message: str, retry_after: float | None) -> LifecycleError:
    detail = redact(f"{code}: {message}", 500)
    if code in _CAPACITY:
        return CapacityExceeded(detail)
    if code in _BUSY:
        return ProviderBusy(detail, retry_after, refused=code in _REFUSED)
    if code in _INTERRUPTED:
        return StreamInterrupted(detail)
    if code == "not_found":
        return SandboxNotFound(detail)
    if code in {"unauthorized", "forbidden", "sprite_action_not_allowed"}:
        return AccessDenied(detail)
    return RemoteFailure(redact(code, 80), redact(message, 400))


def _seconds(value: str | None) -> float | None:
    try:
        return max(float(value), 0.0) if value else None
    except ValueError:
        return None


def _decode(event: Json, key: str) -> bytes:
    text = event.get(key) or ""
    try:
        return base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError):
        raise StreamInterrupted(f"{key} is not the base64 that was asked for") from None


def _is_json(response: httpx.Response) -> bool:
    try:
        response.json()
    except ValueError:
        return False
    return True


def _items(body: Any, key: str, needed: str | None = None) -> list[Json]:
    found = body.get(key) if isinstance(body, dict) else None
    if not isinstance(found, list) or not all(
        isinstance(item, dict) and (needed is None or needed in item) for item in found
    ):
        raise StreamInterrupted(f"the answer has no list of {key}")
    return found


def _object(body: Any) -> Json:
    if not isinstance(body, dict):
        raise StreamInterrupted("the answer is not an object")
    inner = body.get("data")
    return inner if "name" not in body and isinstance(inner, dict) else body


def _seg(text: str) -> str:
    return quote(text, safe="")


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False
