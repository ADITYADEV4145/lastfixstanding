"""The two ends of what an evaluation Sprite sends back. Local, nothing here reaches Fly.io."""

from __future__ import annotations

import io
import socket
import tarfile
from pathlib import Path

import pytest
from forkcast.evaluation import InfrastructureError
from forkcast.lifecycle import RuntimeSettings, trialkit
from forkcast.lifecycle.runtime import SpritesRuntime


def test_words_about_the_port_count_only_while_somebody_holds_it(tmp_path: Path) -> None:
    log = tmp_path / "server.log"
    log.write_text("[Errno 98] address already in use")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = str(sock.getsockname()[1])
        assert trialkit.ready(str(log), "1", port, "X=y", "1") == 4
        sock.listen()
        assert trialkit.taken(port) == 5
        assert trialkit.ready(str(log), "1", port, "X=y", "1") == 5


def unpack(packed: bytes, scratch: Path) -> Path:
    runtime = SpritesRuntime.__new__(SpritesRuntime)
    runtime._settings = RuntimeSettings()
    return runtime._unpack(packed, str(scratch))


def packed(*names: str) -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as tar:
        for name in names:
            entry = tarfile.TarInfo(name)
            entry.size = 1
            tar.addfile(entry, io.BytesIO(b"x"))
    return out.getvalue()


def test_the_copy_of_a_store_holds_three_plain_files_at_most(tmp_path: Path) -> None:
    assert unpack(packed("lastdrop.db", "lastdrop.db-wal"), tmp_path).read_bytes() == b"x"
    for names in (["../lastdrop.db"], ["lastdrop.db.sh"], ["lastdrop.db"] * 4):
        with pytest.raises(InfrastructureError, match="strange entry"):
            unpack(packed(*names), tmp_path)


def test_a_sparse_entry_is_refused_before_it_is_unpacked(tmp_path: Path) -> None:
    """The header claims a terabyte of holes in a file of half a kilobyte."""
    huge = 2**40
    entry = tarfile.TarInfo("lastdrop.db")
    entry.pax_headers = {
        "GNU.sparse.major": "0",
        "GNU.sparse.minor": "1",
        "GNU.sparse.map": f"{huge},0",
        "GNU.sparse.size": str(huge),
        "GNU.sparse.name": "lastdrop.db",
    }
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w", format=tarfile.PAX_FORMAT) as tar:
        tar.addfile(entry)
    with pytest.raises(InfrastructureError, match="strange entry"):
        unpack(out.getvalue(), tmp_path)
