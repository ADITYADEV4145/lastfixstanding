"""The local builder runs for real. The Sprites cases run against the mocked API."""

# ruff: noqa: ASYNC110, ASYNC240, S603, S607
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import httpx
import pytest
from forkcast.contracts.models import ExecutionMode, SandboxRef, StoreState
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


def read_store(path: Path, initial_stock: int) -> StoreState:
    out = subprocess.run(
        ["python3", "-c", _DUMP, str(path)], capture_output=True, text=True, check=True
    )
    stock, orders = json.loads(out.stdout)
    return StoreState(initial_stock=initial_stock, stock=stock, orders=orders, charges=[])


_DUMP = """
import json, sqlite3, sys
db = sqlite3.connect(sys.argv[1])
rows = db.execute("select order_id, request_id, buyer_id, quantity, status from orders").fetchall()
names = ("order_id", "request_id", "buyer_id", "quantity", "status")
print(json.dumps([db.execute("select stock from items").fetchone()[0],
                  [dict(zip(names, r)) for r in rows]]))
"""


async def prepared_on_the_mock(
    fake: FakeSprites, repo: Path, commit: str
) -> tuple[RepositoryTemplateBuilder, SandboxRef]:
    life = fake.lifecycle()
    builder = LinkedUv(life, repo, fixture_digest=FIXTURE, install_env=OFFLINE)
    built = await builder.prepare(make_spec(repo, commit, ExecutionMode.SPRITES))
    fork = await life.fork(built.sandbox, built.checkpoint, name="e", role="evaluation", labels=[])
    assert await builder.tree_digest(fork) == built.source_tree_sha256
    return builder, fork


class LinkedUv(RepositoryTemplateBuilder):
    """Uses this machine's uv in place of installing one from PyPI."""

    async def _do(self, ref: SandboxRef, argv, what: str, **kwargs):  # type: ignore[no-untyped-def]
        if what == "install uv":
            import shutil

            uv = shutil.which("uv")
            assert uv is not None
            target = argv[0].rsplit("/", 1)[0] + "/uv"
            argv = ["ln", "-s", uv, target]
        return await super()._do(ref, argv, what, **kwargs)


async def test_mocked_sprites_template_closes_the_network_before_the_checkpoint(
    tmp_path: Path, repo: Path
) -> None:
    fake = FakeSprites(tmp_path / "fake")
    fake.root.mkdir()
    commit = make_repo(repo)
    _, fork = await prepared_on_the_mock(fake, repo, commit)
    calls = [(m, p.rsplit("/", 1)[-1], b) for m, p, b in fake.requests]
    policies = [b["rules"] for m, p, b in calls if p == "network"]
    assert policies[0][0] == {"include": "package-registries"}
    assert policies[-1] == [{"domain": "*", "action": "deny"}]
    order = [p for _, p, _ in calls]
    assert order.index("checkpoint") > max(i for i, p in enumerate(order) if p == "network")
    assert fork.role == "evaluation"


async def test_mocked_sprites_runtime_starts_crashes_and_reads_state(
    tmp_path: Path, repo: Path, unused_tcp_port: int
) -> None:
    fake = FakeSprites(tmp_path / "fake")
    fake.root.mkdir()
    builder, fork = await prepared_on_the_mock(fake, repo, make_repo(repo))
    life = builder._lifecycle
    asked: list[str] = []

    class ToLoopback(httpx.AsyncHTTPTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            asked.append(request.url.host)
            request.url = request.url.copy_with(host="127.0.0.1", port=unused_tcp_port)
            return await super().handle_async_request(request)

    def http() -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=ToLoopback())

    async def pid() -> int:
        async with http() as client:
            return int((await client.get(f"{runtime.base_url}/pid")).json()["pid"])

    factory = SpritesRuntimeFactory(
        life,  # type: ignore[arg-type]
        read_store=read_store,
        tree_digest=builder.tree_digest,
        settings=RuntimeSettings(
            port=unused_tcp_port, start_timeout_s=10, infrastructure_error=RuntimeError
        ),
        http=http,
    )
    address = await hub_service_url()(fork, 9100)
    assert address == "http://authoriser--forkcast-hub.sprite.internal"
    runtime = await factory.open(fork, address)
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
    with pytest.raises(RuntimeError, match="not running"):
        await runtime.kill_and_restart()

    await life.put_file(fork, "demo/lastdrop/app/broken", b"")
    with pytest.raises(Exception, match="broken on purpose") as caught:
        await runtime.start(initial_stock=1, server_workers=1)
    assert getattr(caught.value, "code", "") == "application_start"
