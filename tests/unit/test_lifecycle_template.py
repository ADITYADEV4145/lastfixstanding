"""The local builder runs for real. The Sprites cases run against the mocked API."""

# ruff: noqa: ASYNC110, ASYNC240, S603, S607
from __future__ import annotations

import asyncio
import json
import os
import subprocess
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest
from lastfix.contracts.models import ExecutionMode, SandboxRef
from lastfix.evaluation import ApplicationStartError, InfrastructureError
from lastfix.lifecycle import (
    BuiltTemplate,
    LocalLifecycle,
    RepositoryTemplateBuilder,
    RuntimeSettings,
    SpritesRuntimeFactory,
    hub_service_url,
)
from lastfix.lifecycle.errors import TemplateError
from lastfix.lifecycle.treehash import tree_digest

from tests.unit.test_lifecycle_support import (
    FakeSprites,
    LinkedUv,
    alive,
    commit_all,
    make_repo,
    make_spec,
)

FIXTURE = "f" * 64
OFFLINE = {"UV_OFFLINE": "1"}


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    path = tmp_path / "repo"
    path.mkdir()
    return path


def local_builder(tmp_path: Path, repo: Path) -> tuple[LocalLifecycle, RepositoryTemplateBuilder]:
    life = LocalLifecycle(tmp_path / "data")
    builder = RepositoryTemplateBuilder(
        life, repo, fixture_digest=FIXTURE, install_env=OFFLINE, labels=["lastfix-sandbox"]
    )
    return life, builder


async def test_the_local_template_holds_the_commit_and_nothing_else(
    tmp_path: Path, repo: Path
) -> None:
    commit = make_repo(repo)
    (repo / "demo/lastdrop/app/main.py").write_text("uncommitted work")
    life, builder = local_builder(tmp_path, repo)
    built = await builder.prepare(make_spec(repo, commit, ExecutionMode.LOCAL))

    assert isinstance(built, BuiltTemplate)
    work = Path(built.sandbox.workdir)
    assert (work / "demo/lastdrop/app/main.py").read_text() == "app = None\n"
    assert sorted(p.name for p in work.iterdir()) == [".git", "demo"]
    assert sorted(p.name for p in (work / "demo").iterdir()) == ["lastdrop"]
    assert built.source_tree_sha256 == built.checkpoint.tree_sha256
    assert built.source_tree_sha256 == tree_digest(str(work / "demo/lastdrop"))
    assert (built.upstream_commit, built.fixture_digest) == (commit, FIXTURE)

    async def git(*args: str) -> str:
        return (await life.exec(built.sandbox, ["git", *args])).stdout.decode().strip()

    assert await git("rev-list", "--all") == built.first_commit
    assert await git("status", "--porcelain") == ""
    assert built.first_commit != commit
    record = json.loads((work.parent / "provenance.json").read_text())
    assert record["upstream_commit"] == commit and record["first_commit"] == built.first_commit


async def test_a_fork_starts_without_its_template_or_the_network(
    tmp_path: Path, repo: Path
) -> None:
    commit = make_repo(repo)
    life, builder = local_builder(tmp_path, repo)
    built = await builder.prepare(make_spec(repo, commit, ExecutionMode.LOCAL))
    fork = await life.fork(built.sandbox, built.checkpoint, name="a", role="control", labels=[])
    assert await builder.tree_digest(fork) == built.source_tree_sha256
    await life.put_file(fork, "demo/lastdrop/app/new.py", b"x = 1\n")
    assert await builder.tree_digest(fork) != built.source_tree_sha256
    assert await builder.tree_digest(built.sandbox) == built.source_tree_sha256
    await life.destroy(built.sandbox)
    probe = "import uvicorn, sys; print(uvicorn.__file__); print(sys.prefix)"
    python = ".venv/bin/python"
    done = await life.exec(fork, [python, "-c", probe], cwd="demo/lastdrop")
    assert done.exit_code == 0
    assert all(line.startswith(fork.workdir) for line in done.stdout.decode().splitlines())


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        ({"app/.env": "A=1"}, "credential"),
        ({"app/keys.py": "KEY = 'sk-" + "a" * 30 + "'"}, "credential"),
        ({"app/broken": ""}, "start the application"),
    ],
)
async def test_an_unfit_commit_leaves_no_sandbox(
    tmp_path: Path, repo: Path, extra: dict[str, str], message: str
) -> None:
    commit = make_repo(repo, extra)
    life, builder = local_builder(tmp_path, repo)
    with pytest.raises(TemplateError, match=message):
        await builder.prepare(make_spec(repo, commit, ExecutionMode.LOCAL))
    assert await life.list_owned("exp_00aa") == []


async def test_links_and_changed_plans_are_refused(tmp_path: Path, repo: Path) -> None:
    commit = make_repo(repo)
    life, builder = local_builder(tmp_path, repo)
    local = ExecutionMode.LOCAL
    for spec, message in (
        (make_spec(repo, commit, local, lockfile_digest="0" * 64), "lockfile"),
        (make_spec(repo, commit, local, fixture_digest="0" * 64), "fixture"),
        (make_spec(repo, commit, ExecutionMode.SPRITES), "the plan is for"),
    ):
        with pytest.raises(TemplateError, match=message):
            await builder.prepare(spec)
    os.symlink("/etc/passwd", repo / "demo/lastdrop/app/link")
    linked = commit_all(repo)
    with pytest.raises(TemplateError, match="link"):
        await builder.prepare(make_spec(repo, linked, local))
    assert await life.list_owned("exp_00aa") == []


async def prepared_on_the_mock(
    fake: FakeSprites, repo: Path, commit: str
) -> tuple[RepositoryTemplateBuilder, SandboxRef]:
    life = fake.lifecycle()
    builder = LinkedUv(life, repo, fixture_digest=FIXTURE, install_env=OFFLINE)
    built = await builder.prepare(make_spec(repo, commit, ExecutionMode.SPRITES))
    fork = await life.fork(built.sandbox, built.checkpoint, name="e", role="evaluation", labels=[])
    assert await builder.tree_digest(fork) == built.source_tree_sha256
    return builder, fork


class ToLoopback(httpx.AsyncHTTPTransport):
    """Stands in for Fly.io's service addresses."""

    def __init__(self, port: int, asked: list[str]) -> None:
        super().__init__()
        self._port = port
        self._asked = asked

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self._asked.append(request.url.host)
        request.url = request.url.copy_with(host="127.0.0.1", port=self._port)
        return await super().handle_async_request(request)


@asynccontextmanager
async def authoriser_desk(answer: bytes = b'{"error": "not_found"}') -> AsyncIterator[str]:
    """Says what the real authoriser says on a path without a channel."""

    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.readuntil(b"\r\n\r\n")
        writer.write(b"HTTP/1.1 404 Not Found\r\nConnection: close\r\n\r\n" + answer)
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(serve, "127.0.0.1", 0)
    async with server:
        yield f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"


def closed_before_the_checkpoint(fake: FakeSprites) -> bool:
    paths = [p.rsplit("/", 1)[-1] for _, p, _ in fake.requests]
    before = fake.requests[: paths.index("checkpoint")]
    opened, closed = [b["rules"] for _, p, b in before if p.endswith("/network")]
    deny_all = [{"domain": "*", "action": "deny"}]
    return opened[0] == {"include": "package-registries"} and closed == deny_all


async def test_mocked_sprites_build_a_closed_template_and_run_the_application(
    tmp_path: Path, repo: Path, unused_tcp_port: int
) -> None:
    fake = FakeSprites(tmp_path / "fake")
    fake.root.mkdir()
    builder, fork = await prepared_on_the_mock(fake, repo, make_repo(repo))
    assert closed_before_the_checkpoint(fake)
    life = builder._lifecycle
    asked: list[str] = []

    def http(base_url: str) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=base_url, transport=ToLoopback(unused_tcp_port, asked))

    async def pid() -> int:
        async with http(runtime.base_url) as client:
            return int((await client.get("/pid")).json()["pid"])

    factory = SpritesRuntimeFactory(
        life,  # type: ignore[arg-type]
        settings=RuntimeSettings(
            service=lambda lane: ("lastdrop", unused_tcp_port), start_timeout_s=10
        ),
        http=http,
    )
    address = await hub_service_url()(fork, 9100)
    assert address == "http://authoriser--lastfix-hub.sprite.internal:9100"
    async with authoriser_desk(b"502 from something else") as elsewhere:
        fake.aliases[address] = elsewhere
        runtime = await factory.open(fork, address)
        with pytest.raises(InfrastructureError, match="0 of 50 connections were answered"):
            await runtime.start(initial_stock=3, server_workers=1)
        await runtime.close()
    desk = authoriser_desk()
    fake.aliases[address] = await desk.__aenter__()
    asked.clear()
    runtime = await factory.open(fork, address)
    assert runtime.source_tree_sha256 == await builder.tree_digest(fork)
    with pytest.raises(InfrastructureError, match="are in use"):
        await factory.open(fork, address)
    await runtime.start(initial_stock=3, server_workers=2)
    assert set(asked) == {f"lastdrop--{fork.name}.sprite.internal"}
    assert (await runtime.read_state()).stock == 3
    first = await pid()
    await runtime.kill_and_restart()
    assert await pid() != first
    assert not alive(first)
    await runtime.start(initial_stock=1, server_workers=1)
    assert (await runtime.read_state()).stock == 1
    await runtime.stop()
    with pytest.raises(httpx.ConnectError):
        await pid()
    with pytest.raises(InfrastructureError, match="not running"):
        await runtime.kill_and_restart()

    # An answer on the port is no proof. Here a stranger gives a perfectly healthy one.
    asked.clear()
    stranger = subprocess.Popen(  # noqa: ASYNC220
        [f"{_app(fake, fork)}/.venv/bin/python", "-m", "uvicorn", "app.main:app"]
        + ["--host", "127.0.0.1", "--port", str(unused_tcp_port)],
        cwd=_app(fake, fork),
        stderr=subprocess.DEVNULL,
    )
    try:
        while not await _answers(http(runtime.base_url)):
            await asyncio.sleep(0.05)
        asked.clear()
        with pytest.raises(InfrastructureError, match="another program holds port"):
            await runtime.start(initial_stock=1, server_workers=1)
        assert asked == []
    finally:
        stranger.kill()
        stranger.wait()

    await life.put_file(fork, "demo/lastdrop/app/broken", b"")
    with pytest.raises(ApplicationStartError, match="broken on purpose"):
        await runtime.start(initial_stock=1, server_workers=1)
    await runtime.close()
    await (await factory.open(fork, address)).close()
    await desk.__aexit__(None, None, None)


def _app(fake: FakeSprites, fork: SandboxRef) -> Path:
    return fake.home(fork.name) / "repo/demo/lastdrop"


async def _answers(client: httpx.AsyncClient) -> bool:
    async with client:
        try:
            return (await client.get("/health")).status_code == 200
        except httpx.HTTPError:
            return False
