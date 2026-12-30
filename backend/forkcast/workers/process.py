from __future__ import annotations

import asyncio
import contextlib
import os
import signal
from collections.abc import Mapping, Sequence
from pathlib import Path

from ..contracts.interfaces import ExecResult
from ..evaluation.keeper import end
from ..leftovers import new_marker, scratch

PASSED_THROUGH = (
    "PATH",
    "LANG",
    "LC_ALL",
    "HTTPS_PROXY",
    "NO_PROXY",
    "SSL_CERT_FILE",
    "NODE_EXTRA_CA_CERTS",
)


async def _read(stream: asyncio.StreamReader, limit: int) -> tuple[bytes, bool]:
    kept = bytearray()
    truncated = False
    while chunk := await stream.read(65_536):
        room = limit - len(kept)
        truncated = truncated or len(chunk) > room
        kept += chunk[: max(room, 0)]
    return bytes(kept), truncated


async def _feed(stream: asyncio.StreamWriter, data: bytes) -> None:
    with contextlib.suppress(BrokenPipeError, ConnectionResetError):
        stream.write(data)
        await stream.drain()
    stream.close()


async def run_process(
    argv: Sequence[str],
    *,
    cwd: Path,
    env: Mapping[str, str],
    stdin: bytes = b"",
    timeout_s: float,
    max_output_bytes: int = 1_000_000,
) -> ExecResult:
    """Run a program on the controller. Nothing it started is left when this returns."""
    marker = new_marker("FORKCAST_RUN")
    with scratch(marker):
        return await _run(argv, cwd, env, stdin, timeout_s, max_output_bytes, marker)


async def _run(
    argv: Sequence[str],
    cwd: Path,
    env: Mapping[str, str],
    stdin: bytes,
    timeout_s: float,
    max_output_bytes: int,
    marker: str,
) -> ExecResult:
    name, _, value = marker.partition("=")
    inherited = {k: os.environ[k] for k in PASSED_THROUGH if k in os.environ}
    process = await asyncio.create_subprocess_exec(
        *argv,
        cwd=cwd,
        env={**inherited, "HOME": str(cwd), **env, name: value},
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        start_new_session=True,
    )
    assert process.stdin and process.stdout and process.stderr  # noqa: S101
    work = asyncio.gather(
        _feed(process.stdin, stdin),
        _read(process.stdout, max_output_bytes),
        _read(process.stderr, max_output_bytes),
        process.wait(),
    )
    try:
        async with asyncio.timeout(timeout_s):
            _, (out, cut_out), (err, cut_err), code = await work
        return ExecResult(code, out, err, truncated=cut_out or cut_err)
    except TimeoutError:
        return ExecResult(-1, b"", b"", timed_out=True)
    finally:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGKILL)
        await asyncio.shield(asyncio.to_thread(end, marker))
        if process.returncode is None:
            await process.wait()
