"""The local builder runs for real. The Sprites cases run against the mocked API."""

# ruff: noqa: ASYNC110, ASYNC240, S603, S607
from __future__ import annotations

import asyncio
import json
import os
import subprocess
from pathlib import Path

import httpx
import pytest
from forkcast.contracts.models import ExecutionMode, SandboxRef
from forkcast.evaluation import ApplicationStartError, InfrastructureError
from forkcast.lifecycle import (
    BuiltTemplate,
    LocalLifecycle,
    RepositoryTemplateBuilder,
    RuntimeSettings,
    SpritesRuntimeFactory,
    hub_service_url,
)
from forkcast.lifecycle.errors import TemplateError
from forkcast.lifecycle.treehash import tree_digest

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
        life, repo, fixture_digest=FIXTURE, install_env=OFFLINE, labels=["forkcast-sandbox"]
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


async def test_mocked_sprites_template_closes_the_network_before_the_checkpoint(
    tmp_path: Path, repo: Path
) -> None:
    fake = FakeSprites(tmp_path / "fake")
    fake.root.mkdir()
    commit = make_repo(repo)
    _, fork = await prepared_on_the_mock(fake, repo, commit)
    calls = [(m, p.rsplit("/", 1)[-1], b) for m, p, b in fake.requests]
    saved = [p for _, p, _ in calls].index("checkpoint")
    policies = [b["rules"] for _, p, b in calls[:saved] if p == "network"]
    assert policies[0][0] == {"include": "package-registries"}
    assert policies[-1] == [{"domain": "*", "action": "deny"}]
    assert fork.role == "evaluation"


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


async def test_mocked_sprites_runtime_starts_crashes_and_reads_state(
    tmp_path: Path, repo: Path, unused_tcp_port: int
) -> None:
    fake = FakeSprites(tmp_path / "fake")
    fake.root.mkdir()
    builder, fork = await prepared_on_the_mock(fake, repo, make_repo(repo))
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
    assert address == "http://authoriser--forkcast-hub.sprite.internal"
    runtime = await factory.open(fork, address)
    assert runtime.source_tree_sha256 == await builder.tree_digest(fork)
    with pytest.raises(InfrastructureError, match="lanes are in use"):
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


def _app(fake: FakeSprites, fork: SandboxRef) -> Path:
    return fake.home(fork.name) / "repo/demo/lastdrop"


async def _answers(client: httpx.AsyncClient) -> bool:
    async with client:
        try:
            return (await client.get("/health")).status_code == 200
        except httpx.HTTPError:
            return False
