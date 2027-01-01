"""Helpers for the lifecycle tests.

FakeSprites is a mock of the HTTP API. It answers in the documented shapes and really runs the
commands it is given, in local folders. Passing against it says nothing about Fly.io.
"""

# ruff: noqa: ASYNC110, ASYNC240, S603, S607
from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import os
import re
import shutil
import signal
import subprocess
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
from lastfix.contracts.models import ExecutionMode, ExperimentSpec, SandboxRef
from lastfix.lifecycle import (
    RepositoryTemplateBuilder,
    SpritesApi,
    SpritesApiConfig,
    SpritesLifecycle,
    SpritesSettings,
    lockfile_digest,
)

HOME = "/home/sprite-under-test"
Answer = Callable[[httpx.Request], httpx.Response]

STORE_APP = {
    "app/__init__.py": "",
    "app/initdb.py": (
        "import os, sqlite3, sys\n"
        "db = sqlite3.connect(os.environ['LASTDROP_DB'])\n"
        "db.executescript('CREATE TABLE items(item_id, name, stock, price_cents);'\n"
        "  'CREATE TABLE orders(order_id, item_id, buyer_id, request_id, quantity, status,'\n"
        "  ' created_at);')\n"
        "db.executemany('INSERT INTO items VALUES (?,?,?,?)', [\n"
        "  ('last-drop', 'Last Drop Hoodie', int(sys.argv[2]), 4900),\n"
        "  ('canvas-tote', 'Canvas Tote', 12, 1800)])\n"
        "db.commit()\n"
    ),
    "app/main.py": "app = None\n",
    "pyproject.toml": (
        '[project]\nname = "stand-in"\nversion = "1"\nrequires-python = ">=3.12"\n'
        'dependencies = ["uvicorn"]\n[tool.uv]\npackage = false\n'
        '[tool.uv.sources]\nuvicorn = { path = "vendor/uvicorn-9.9.9-py3-none-any.whl" }\n'
    ),
}

# Answers /health and /pid and refuses purchases. Takes the arguments of the real server, so no
# test needs PyPI.
STAND_IN_SERVER = """
import argparse, http.server, json, os, sys
args = argparse.ArgumentParser()
args.add_argument("app")
args.add_argument("--host")
args.add_argument("--port", type=int)
args.add_argument("--workers", type=int, default=1)
args.add_argument("--no-access-log", action="store_true")
args.add_argument("--header", default="x-none:")
args = args.parse_args()
if os.path.exists("app/broken"):
    sys.exit("broken on purpose")

class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = {"pid": os.getpid()} if self.path == "/pid" else {"status": "ok", "api_version": "1"}
        self.answer(200, body)

    def do_POST(self):
        while size := int(self.rfile.readline(), 16):
            self.rfile.read(size + 2)
        self.answer(422, {})

    def answer(self, status, body):
        self.send_response(status)
        self.send_header(*args.header.split(":", 1))
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    def log_message(self, *_):
        pass

http.server.ThreadingHTTPServer.request_queue_size = 128
server = http.server.ThreadingHTTPServer((args.host, args.port), Handler)
print("Uvicorn running on this port", file=sys.stderr)
print("Application startup complete.\\n" * args.workers, file=sys.stderr, flush=True)
server.serve_forever()
"""


def make_repo(root: Path, extra: dict[str, str] | None = None) -> str:
    """A throwaway repository with the stand-in under demo/lastdrop. Returns its commit."""
    app = root / "demo/lastdrop"
    for name, text in {**STORE_APP, **(extra or {})}.items():
        path = app / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    (app / "vendor").mkdir()
    info = "uvicorn-9.9.9.dist-info"
    with zipfile.ZipFile(app / "vendor/uvicorn-9.9.9-py3-none-any.whl", "w") as wheel:
        wheel.writestr("uvicorn/__init__.py", "")
        wheel.writestr("uvicorn/__main__.py", STAND_IN_SERVER)
        wheel.writestr(f"{info}/METADATA", "Metadata-Version: 2.1\nName: uvicorn\nVersion: 9.9.9\n")
        wheel.writestr(
            f"{info}/WHEEL",
            "Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
        )
        wheel.writestr(f"{info}/RECORD", "")
    subprocess.run(["uv", "lock", "--offline", "-q"], cwd=app, check=True)
    (root / "evaluation").mkdir(exist_ok=True)
    (root / "evaluation/heldout.json").write_text("{}")
    return commit_all(root)


def commit_all(root: Path) -> str:
    git = ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    subprocess.run([*git, "init", "-q", "-b", "main"], check=True)
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "base"], check=True)
    done = subprocess.run([*git, "rev-parse", "HEAD"], check=True, capture_output=True, text=True)
    return done.stdout.strip()


def make_spec(repo: Path, commit: str, mode: ExecutionMode, **changes: Any) -> ExperimentSpec:
    case = {
        "case_id": "one",
        "title": "one buyer",
        "origin": "fixed",
        "params": {},
        "seeds": [1],
        "invariants": ["sales_within_stock"],
    }
    values = {
        "experiment_id": "exp_00aa",
        "project_id": "prj_1",
        "goal": "keep the last drop honest",
        "base_commit": commit,
        "fixture_id": "stand-in",
        "fixture_digest": "f" * 64,
        "lockfile_digest": lockfile_digest(repo, commit),
        "evaluator_version": "1",
        "mode": mode,
        "hypotheses": [
            {"candidate_id": "a", "title": "t", "approach": "a", "rationale": "r"}
            | {"expected_strength": "e", "differs_by": "d"}
        ],
        "constraints": [
            {"constraint_id": "c", "description": "d", "invariant": "sales_within_stock"}
        ],
        "initial_cases": [case],
        "heldout_suite_version": "1",
        "heldout_suite_digest": "e" * 64,
        "allowed_paths": ["demo/lastdrop/app/**"],
    }
    return ExperimentSpec.model_validate(values | changes)


def alive(pid: int) -> bool:
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except FileNotFoundError:
        return False


def running(seconds: str) -> list[int]:
    """Live `sleep` processes started with exactly this number."""
    found = []
    for entry in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            if entry.read_bytes().split(b"\0")[:2] == [b"sleep", seconds.encode()]:
                found.append(int(entry.parent.name))
        except OSError:
            continue
    return found


def ndjson(*events: dict[str, Any]) -> httpx.Response:
    text = "".join(json.dumps(e) + "\n" for e in events)
    return httpx.Response(200, text=text, headers={"content-type": "application/x-ndjson"})


def refusal(status: int, code: str, **headers: str) -> httpx.Response:
    body = {"error": {"code": code, "message": "no", "details": {}, "request_id": "r1"}}
    return httpx.Response(status, json=body, headers=headers)


class LinkedUv(RepositoryTemplateBuilder):
    """Uses this machine's uv in place of installing one from PyPI."""

    async def _do(self, ref: SandboxRef, argv: Any, what: str, **kwargs: Any) -> Any:
        if what == "install uv":
            uv = shutil.which("uv")
            assert uv is not None
            argv = ["ln", "-s", uv, argv[0].rsplit("/", 1)[0] + "/uv"]
        return await super()._do(ref, argv, what, **kwargs)


class FakeSprites:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.sprites: dict[str, dict[str, Any]] = {}
        self.sessions: dict[str, tuple[str, asyncio.subprocess.Process]] = {}
        self.requests: list[tuple[str, str, Any]] = []
        self.planned: list[tuple[str, str, Answer]] = []
        self.commands: dict[str, list[str]] = {}
        self.readers: set[asyncio.Task[Any]] = set()
        self.grants: list[dict[str, Any]] = []
        self.count = 0
        # Addresses that only exist inside Fly.io, and what stands in for them here.
        self.aliases: dict[str, str] = {}

    def plan(self, method: str, path: str, answer: Answer | httpx.Response) -> None:
        """The next matching request gets this answer and never reaches the fake."""
        reply = answer if callable(answer) else (lambda _: answer)
        self.planned.append((method, path, reply))

    def lifecycle(self, **settings: Any) -> SpritesLifecycle:
        http = httpx.AsyncClient(transport=httpx.MockTransport(self.handle))
        config = SpritesApiConfig(
            base_url="https://sprites.invalid/v1", token="t", max_retry_wait_s=0.01
        )
        chosen = SpritesSettings(home=HOME, poll_s=0.01, **settings)
        return SpritesLifecycle(SpritesApi(config, http), self.root / "ledger.json", chosen)

    def home(self, name: str) -> Path:
        return self.root / "sprites" / name

    def view(self, name: str) -> dict[str, Any]:
        return {k: v for k, v in self.sprites[name].items() if k != "checkpoints"}

    def add(self, name: str, labels: list[str], source: Path | None = None) -> None:
        self.count += 1
        self.sprites[name] = {
            "id": f"sprite-{self.count}",
            "name": name,
            "status": "running",
            "labels": labels,
            "checkpoints": [],
        }
        if source is None:
            self.home(name).mkdir(parents=True)
        else:
            shutil.copytree(source, self.home(name), symlinks=True)

    async def handle(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["sprites-api-version"] == "2026-12-01"
        path = request.url.path.removeprefix("/v1")
        raw = request.content
        written = path.endswith("/fs/write")
        body = json.loads(raw) if raw and not written else {}
        self.requests.append((request.method, path, body))
        for item in self.planned:
            method, pattern, answer = item
            if method == request.method and re.fullmatch(pattern, path):
                self.planned.remove(item)
                return answer(request)
        if path == "/sprites" and request.method == "POST":
            # What Fly.io answered on December 31, 2026 to a token with a name prefix.
            if body["name"].startswith("lfx-") and set(body) != {"name"}:
                what = "labels" if "labels" in body else "cluster or provider parameters"
                return httpx.Response(403, json={"error": f"this token cannot choose {what}"})
            self.add(body["name"], body.get("labels", []))
            return httpx.Response(201, json=self.view(body["name"]))
        if path == "/sprites":
            prefix = request.url.params.get("prefix", "")
            found = [self.view(n) for n in self.sprites if n.startswith(prefix)]
            return httpx.Response(200, json={"sprites": found, "has_more": False})
        if path.startswith("/service-grants"):
            return self.on_grants(request.method, path, body)
        name, _, rest = path.removeprefix("/sprites/").partition("/")
        if name not in self.sprites:
            return refusal(404, "not_found")
        if written:
            where = Path(self.local(name, request.url.params["path"]))
            where.write_bytes(raw)
            where.chmod(int(request.url.params["mode"], 8))
            return httpx.Response(200, json={})
        return await self.on_sprite(request.method, name, rest, body)

    def local(self, name: str, text: str) -> str:
        aliases = {**self.aliases, HOME: str(self.home(name))}
        for documented, local in aliases.items():
            text = text.replace(documented, local)
        return text

    def on_grants(self, method: str, path: str, body: Any) -> httpx.Response:
        if method == "GET":
            return httpx.Response(200, json={"data": self.grants, "pagination": {}})
        if method == "POST":
            self.grants.append(body)
            return ndjson({"type": "service_grant", **body})
        service, gone = path.split("/")[2:]
        self.grants = [g for g in self.grants if (g["service_name"], g["id"]) != (service, gone)]
        return ndjson({"type": "service_grant_deleted", "id": gone})

    async def on_sprite(self, method: str, name: str, rest: str, body: Any) -> httpx.Response:
        sprite = self.sprites[name]
        if not rest:
            if method == "DELETE":
                del self.sprites[name]
                shutil.rmtree(self.home(name))
                return httpx.Response(204)
            if method == "PUT":
                sprite["labels"] = body["labels"]
            return httpx.Response(200, json=self.view(name))
        if rest == "policy/network" and method == "GET":
            return httpx.Response(200, json={"rules": sprite.get("policy", [])})
        if rest == "policy/network":
            sprite["policy"] = body["rules"]
            return httpx.Response(200, json=body)
        if rest.startswith("services/"):
            sprite.setdefault("services", {})[rest.removeprefix("services/")] = body
            return ndjson({"type": "sprite", "name": name})
        if rest == "stop":
            mark = f"FAKE_SPRITE={self.home(name)}".encode()
            for entry in Path("/proc").glob("[0-9]*/environ"):
                with contextlib.suppress(OSError):
                    if mark in entry.read_bytes().split(b"\0"):
                        os.kill(int(entry.parent.name), signal.SIGKILL)
            return ndjson({"type": "sprite_stopped", "status": "stopped"})
        if rest == "checkpoint":
            shutil.copytree(self.home(name), self.root / "saved" / body["id"], symlinks=True)
            sprite["checkpoints"].append(body["id"])
            return ndjson(
                {"type": "info", "data": "saving"}, {"type": "info", "data": f"  ID: {body['id']}"}
            )
        if rest == "checkpoints":
            rows = [{"id": c, "create_time": None} for c in sprite["checkpoints"]]
            return httpx.Response(200, json=rows)
        if rest == "fork":
            new = body["new_sprite_name"]
            if body["id"] not in sprite["checkpoints"]:
                return refusal(404, "not_found")
            self.add(new, list(sprite["labels"]), self.root / "saved" / body["id"])
            if "policy" in sprite:
                self.sprites[new]["policy"] = sprite["policy"]
            return ndjson(
                {"type": "sprite_status", "status": "booting"},
                # Without an id, as Fly.io answered on December 31, 2026.
                {"type": "fork", "sprite": {"name": new, "labels": sprite["labels"]}},
            )
        if rest == "exec" and method == "GET":
            rows = [
                {"id": sid, "command": " ".join(self.commands[sid]), "is_active": True}
                for sid, (owner, _) in self.sessions.items()
                if owner == name
            ]
            return httpx.Response(200, json={"count": len(rows), "sessions": rows})
        if rest == "exec":
            return await self.exec(name, body)
        if killed := re.fullmatch(r"exec/([^/]+)/kill", rest):
            self.signal(self.sessions[killed.group(1)][1])
            return httpx.Response(200, json={"type": "complete", "signal": body["signal"]})
        raise AssertionError(f"unexpected {method} {name}/{rest}")

    @staticmethod
    def signal(process: asyncio.subprocess.Process) -> None:
        if process.returncode is None:
            process.send_signal(signal.SIGKILL)

    async def exec(self, name: str, body: dict[str, Any]) -> httpx.Response:
        if not all(body["argv"]):
            return refusal(400, "invalid_argv")

        def here(text: str) -> str:
            return self.local(name, text)

        folder = here(body.get("dir") or HOME)
        Path(folder).mkdir(parents=True, exist_ok=True)
        env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "FAKE_SPRITE": str(self.home(name))}
        env |= {k: here(v) for k, v in body.get("env", {}).items()}
        process = await asyncio.create_subprocess_exec(
            *(here(a) for a in body["argv"]),
            cwd=folder,
            env=env,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        self.count += 1
        sid = f"s{self.count}"
        self.sessions[sid] = (name, process)
        self.commands[sid] = body["argv"]
        # A client that hangs up does not end the command, so neither does it here.
        reading = asyncio.create_task(process.communicate())
        self.readers.add(reading)
        out, err = await asyncio.shield(reading)
        self.sessions.pop(sid, None)
        out = out.replace(str(self.home(name)).encode(), HOME.encode())
        code = process.returncode or 0
        limit = body["max_output_bytes"]
        return ndjson(
            {
                "type": "exec",
                "exit_status": 128 - code if code < 0 else code,
                "stdout": base64.b64encode(out[:limit]).decode(),
                "stderr": base64.b64encode(err).decode(),
                "truncated": len(out) > limit,
            }
        )
