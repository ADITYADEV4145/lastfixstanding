from __future__ import annotations

import asyncio
import io
import json
import logging
import os
import re
import secrets
import shutil
import subprocess
import sys
import tarfile
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..contracts.interfaces import ExecResult, LifecycleProvider, PreparedTemplate
from ..contracts.models import ExecutionMode, ExperimentSpec, SandboxRef
from ..security.hashing import sha256_bytes
from ..security.redact import redact
from . import treehash
from .errors import TemplateError
from .network import BUILD_POLICY, run_policy
from .sprites import SpritesLifecycle

log = logging.getLogger("lastfix.lifecycle")

SUBTREE = "demo/lastdrop"
UV_VERSION = "0.11.32"
MAX_ARCHIVE = 8_000_000

_SECRET_TEXT = re.compile(
    rb"gh[pousr]_[A-Za-z0-9]{30,}|github_pat_\w{30,}|sk-[A-Za-z0-9_-]{24,}|pcsk_[\w-]{20,}"
    rb"|fm[12]_[A-Za-z0-9+/=_-]{24,}|FlyV1 [A-Za-z0-9]|AKIA[0-9A-Z]{16}|xox[abprs]-[\w-]{10,}"
    rb"|-----BEGIN [A-Z ]*PRIVATE KEY-----"
)
_SECRET_NAME = re.compile(
    r"(^|/)(\.env(\..+)?|\.netrc|\.npmrc|\.pypirc|id_(rsa|dsa|ecdsa|ed25519)|credentials)$"
    r"|\.(pem|key|p12|pfx)$"
)
_GIT_ENV = {
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_AUTHOR_NAME": "Last Fix Standing",
    "GIT_AUTHOR_EMAIL": "lastfix@example.invalid",
    "GIT_COMMITTER_NAME": "Last Fix Standing",
    "GIT_COMMITTER_EMAIL": "lastfix@example.invalid",
    "GIT_AUTHOR_DATE": "2026-01-01T00:00:00Z",
    "GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z",
}
_EXCLUDE = (
    b".venv/\n__pycache__/\n*.pyc\n.pytest_cache/\n.ruff_cache/\n.mypy_cache/\n*.db\n*.db-*\n"
)

_TREEHASH = Path(treehash.__file__).read_text()
_READY = """
import json, os, socket, subprocess, sys, time, urllib.request
with socket.socket() as probe:
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
argv = [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)]
server = subprocess.Popen(argv, stdout=sys.stderr)
try:
    for _ in range(200):
        if server.poll() is not None:
            sys.exit("the application exited at start")
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2) as reply:
                print(json.dumps(json.load(reply)))
                sys.exit(0)
        except OSError:
            time.sleep(0.1)
    sys.exit("the application did not answer")
finally:
    server.kill()
    server.wait()
"""


@dataclass(frozen=True, slots=True)
class BuiltTemplate(PreparedTemplate):
    upstream_commit: str
    first_commit: str
    lockfile_digest: str


def read_subtree(repo: Path, commit: str, subtree: str = SUBTREE) -> bytes:
    """The subtree of one commit as a tar, without history. Uncommitted work never gets in."""
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise TemplateError("the commit is not a full SHA")
    listed = _git(repo, "ls-tree", "-r", "-z", commit, "--", subtree).split(b"\0")
    modes = {entry.split(b" ", 1)[0] for entry in listed if entry}
    if not modes:
        raise TemplateError(f"{subtree} does not exist in {commit}")
    if not modes <= {b"100644", b"100755"}:
        raise TemplateError(f"{subtree} holds a link or a submodule")
    archive = _git(repo, "archive", "--format=tar", commit, "--", subtree)
    if len(archive) > MAX_ARCHIVE:
        raise TemplateError(f"{subtree} is larger than {MAX_ARCHIVE} bytes")
    return archive


def lockfile_digest(repo: Path, commit: str, subtree: str = SUBTREE) -> str:
    """What `ExperimentSpec.lockfile_digest` has to be for this commit."""
    return sha256_bytes(_git(repo, "show", f"{commit}:{subtree}/uv.lock"))


async def source_digest(
    lifecycle: LifecycleProvider, ref: SandboxRef, *, python: str, subtree: str = SUBTREE
) -> str:
    """The evaluator's tree digest of the application, computed where the application is."""
    argv = [python, "-I", "-c", _TREEHASH, f"{ref.workdir}/{subtree}"]
    done = await lifecycle.exec(ref, argv, timeout_s=60)
    digest = done.stdout.decode(errors="replace").strip()
    if done.exit_code != 0 or not re.fullmatch(r"[0-9a-f]{64}", digest):
        detail = redact(done.stderr.decode(errors="replace").strip(), 300)
        raise TemplateError(
            f"could not digest the source on {ref.name} (exit {done.exit_code}): {detail}"
        )
    return digest


class RepositoryTemplateBuilder:
    """Turns the pinned commit into a prepared sandbox and one checkpoint of it.

    `fixture_digest` is the digest of the approved clean shop. The rows themselves are made by
    the application's own seed command, and the evaluator checks them again in every trial.
    """

    def __init__(
        self,
        lifecycle: LifecycleProvider,
        repo: Path,
        *,
        fixture_digest: str,
        subtree: str = SUBTREE,
        install_env: Mapping[str, str] | None = None,
        python: str | None = None,
        app_python: str | None = None,
        build_policy: Sequence[Mapping[str, Any]] = BUILD_POLICY,
        policy: Sequence[Mapping[str, Any]] | None = None,
        labels: Sequence[str] = (),
    ) -> None:
        self._lifecycle = lifecycle
        self._repo = repo
        self._fixture_digest = fixture_digest
        self._subtree = subtree.strip("/")
        self._install_env = dict(install_env or {})
        self._local = lifecycle.mode is ExecutionMode.LOCAL
        self._python = python or (sys.executable if self._local else "python3")
        self._app_python = app_python or (sys.executable if self._local else "3.12")
        self._build_policy = list(build_policy)
        self._policy = list(policy) if policy is not None else run_policy()
        self._labels = list(labels)

    async def prepare(self, spec: ExperimentSpec) -> PreparedTemplate:
        if spec.mode is not self._lifecycle.mode:
            raise TemplateError(f"the plan is for {spec.mode}, this is {self._lifecycle.mode}")
        if spec.fixture_digest != self._fixture_digest:
            raise TemplateError("the plan names another fixture")
        archive = await asyncio.to_thread(read_subtree, self._repo, spec.base_commit, self._subtree)
        expected, lock = await asyncio.to_thread(self._inspect, archive)
        if lock != spec.lockfile_digest:
            raise TemplateError("the lockfile is not the one in the plan")

        ref = await self._lifecycle.create(
            name="template", experiment_id=spec.experiment_id, labels=self._labels
        )
        try:
            return await self._build(ref, spec, archive, expected, lock)
        except BaseException:
            await self._discard(ref)
            raise

    async def tree_digest(self, ref: SandboxRef) -> str:
        return await source_digest(self._lifecycle, ref, python=self._python, subtree=self._subtree)

    async def _build(
        self, ref: SandboxRef, spec: ExperimentSpec, archive: bytes, expected: str, lock: str
    ) -> BuiltTemplate:
        life = self._lifecycle
        if isinstance(life, SpritesLifecycle):
            await life.set_network_policy(ref, self._build_policy)
        packed = f".upload-{secrets.token_hex(6)}.tar"
        await self._do(ref, ["mkdir", "-p", ref.workdir], "make the work folder", cwd=_home(ref))
        await life.put_file(ref, packed, archive)
        await self._do(ref, ["tar", "-xf", packed, "--no-same-owner"], "unpack the source")
        await self._do(ref, ["rm", "-f", packed], "remove the upload")
        await self._same_tree(ref, expected, "after unpacking")

        await self._install(ref)
        if isinstance(life, SpritesLifecycle):
            await life.set_network_policy(ref, self._policy)

        python = f"{self._app(ref)}/.venv/bin/python"
        fixture = f"{_home(ref)}/fixture"
        await self._do(ref, ["mkdir", "-p", fixture], "make the fixture folder")
        app_env = {
            "LASTDROP_DB": f"{fixture}/lastdrop.db",
            "LASTDROP_AUTHORISER_URL": "http://127.0.0.1:9",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        seed = [python, "-m", "app.initdb", "--stock", "1"]
        await self._do(ref, seed, "seed the shop", cwd=self._app(ref), env=app_env)
        ready = await self._do(
            ref, [python, "-c", _READY], "start the application", cwd=self._app(ref), env=app_env
        )
        if json.loads(ready.stdout) != {"status": "ok", "api_version": "1"}:
            raise TemplateError("the application's health answer is not the agreed one")

        first_commit = await self._commit(ref)
        provenance = {
            "experiment_id": spec.experiment_id,
            "upstream_commit": spec.base_commit,
            "first_commit": first_commit,
            "source_tree_sha256": expected,
            "lockfile_sha256": lock,
            "fixture_sha256": self._fixture_digest,
        }
        body = json.dumps(provenance, indent=2, sort_keys=True).encode() + b"\n"
        await life.put_file(ref, f"{_home(ref)}/provenance.json", body)
        environment = await self._do(ref, ["env"], "read the environment")
        if _SECRET_TEXT.search(environment.stdout):
            raise TemplateError("the sandbox environment holds something shaped like a credential")
        await self._same_tree(ref, expected, "before the checkpoint")
        await self._do(ref, ["sync"], "flush the disk")
        checkpoint = await life.checkpoint(ref, f"clean template for {spec.experiment_id}")
        await self._same_tree(ref, expected, "after the checkpoint")
        return BuiltTemplate(
            sandbox=ref,
            checkpoint=checkpoint.model_copy(update={"tree_sha256": expected}),
            source_tree_sha256=expected,
            fixture_digest=self._fixture_digest,
            upstream_commit=spec.base_commit,
            first_commit=first_commit,
            lockfile_digest=lock,
        )

    async def _install(self, ref: SandboxRef) -> None:
        """Locked packages in the application's own environment, so a fork needs no network."""
        env = {"UV_LINK_MODE": "copy", "UV_NO_PROGRESS": "1", **self._install_env}
        cache = f"{_home(ref)}/.uv-cache"
        env.setdefault("UV_CACHE_DIR", cache)
        app = self._app(ref)
        if self._local:
            uv = shutil.which("uv")
            if uv is None:
                raise TemplateError("uv is not installed on this machine")
        else:
            tools = f"{_home(ref)}/.tools"
            await self._do(ref, [self._python, "-m", "venv", tools], "make the tool environment")
            pip = [f"{tools}/bin/python", "-m", "pip", "install", "-q", f"uv=={UV_VERSION}"]
            await self._do(ref, pip, "install uv", timeout_s=300)
            uv = f"{tools}/bin/uv"
        # Relocatable, because a local fork lives in another folder than its template.
        venv = [uv, "venv", "--quiet", "--relocatable", "--python", self._app_python, ".venv"]
        await self._do(ref, venv, "make the environment", cwd=app, env=env, timeout_s=300)
        # Every trial starts the application anew and may not write bytecode, so it is made here.
        sync = [uv, "sync", "--quiet", "--frozen", "--no-config", "--compile-bytecode"]
        await self._do(ref, sync, "install the locked packages", cwd=app, env=env, timeout_s=500)
        await self._do(ref, ["rm", "-rf", cache], "remove the package cache")

    async def _commit(self, ref: SandboxRef) -> str:
        git = ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false"]
        await self._do(
            ref, [*git, "init", "-q", "-b", "main", "--template="], "start the repository"
        )
        await self._do(ref, ["mkdir", "-p", ".git/info"], "start the repository")
        await self._lifecycle.put_file(ref, ".git/info/exclude", _EXCLUDE)
        for args in (["add", "--all"], ["commit", "-q", "-m", "LastDrop at the pinned commit"]):
            await self._do(ref, [*git, *args], f"git {args[0]}")
        head = await self._do(ref, [*git, "rev-parse", "HEAD"], "read the first commit")
        return head.stdout.decode().strip()

    async def _same_tree(self, ref: SandboxRef, expected: str, when: str) -> None:
        if await self.tree_digest(ref) != expected:
            raise TemplateError(f"the source on {ref.name} differs from the pinned commit {when}")

    async def _do(
        self,
        ref: SandboxRef,
        argv: Sequence[str],
        what: str,
        *,
        cwd: str | None = None,
        env: Mapping[str, str] | None = None,
        timeout_s: float = 60,
    ) -> ExecResult:
        full = {**_GIT_ENV, **(env or {})}
        log.info("%s: %s", ref.name, what)
        done = await self._lifecycle.exec(ref, argv, cwd=cwd, env=full, timeout_s=timeout_s)
        if done.timed_out:
            raise TemplateError(f"could not {what} on {ref.name} in {timeout_s:g} s")
        if done.exit_code != 0:
            detail = redact(done.stderr.decode(errors="replace").strip(), 600)
            hint = ""
            if what.startswith("install") and not self._local:
                hint = (
                    ". If it could not reach a host, the network rules for the build miss it, see "
                    "BUILD_POLICY in lifecycle/network.py"
                )
            raise TemplateError(
                f"could not {what} on {ref.name} (exit {done.exit_code}): {detail}{hint}"
            )
        return done

    async def _discard(self, ref: SandboxRef) -> None:
        task = asyncio.create_task(self._lifecycle.destroy(ref))
        await asyncio.wait({task}, timeout=60)
        if not task.done() or task.exception():
            log.error(
                "the unfinished template %s was not removed and uses a slot. Remove it with "
                "infrastructure/sprites_admin.py teardown --keep-hub",
                ref.name,
            )

    def _app(self, ref: SandboxRef) -> str:
        return f"{ref.workdir}/{self._subtree}"

    def _inspect(self, archive: bytes) -> tuple[str, str]:
        """Digest and secret check on the controller's own copy, before anything is uploaded."""
        with tempfile.TemporaryDirectory(prefix="lastfix-source-") as scratch:
            with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
                tar.extractall(scratch, filter="data")
            app = Path(scratch, self._subtree)
            for path in sorted(app.rglob("*")):
                name = path.relative_to(app).as_posix()
                if path.is_file() and (
                    _SECRET_NAME.search(name) or _SECRET_TEXT.search(path.read_bytes())
                ):
                    raise TemplateError(f"{name} looks like it holds a credential")
            lock = app / "uv.lock"
            if not lock.is_file():
                raise TemplateError("the application has no uv.lock")
            return treehash.tree_digest(str(app)), sha256_bytes(lock.read_bytes())


def _home(ref: SandboxRef) -> str:
    return ref.workdir.rsplit("/", 1)[0]


def _git(repo: Path, *args: str) -> bytes:
    done = subprocess.run(  # noqa: S603
        ["git", "-C", str(repo), *args],  # noqa: S607
        env={"PATH": os.defpath, "HOME": os.devnull, **_GIT_ENV},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=60,
        check=False,
    )
    if done.returncode != 0:
        detail = redact(done.stderr.decode(errors="replace").strip(), 300)
        raise TemplateError(f"git {args[0]} failed: {detail}")
    return done.stdout
