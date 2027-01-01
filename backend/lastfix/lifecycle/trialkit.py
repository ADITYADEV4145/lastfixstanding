"""What the controller runs inside an evaluation Sprite, one call for each step of a trial.

Standard library only: the text of this file is sent as an argument and run by the Sprite's own
Python, never by the application's. A round trip costs more than the work, so steps are combined.

Exit codes: 3 the application's part failed, 4 no answer in time, 5 the port is not ours,
6 the listener cannot be seen, 7 the way to the authoriser is too narrow.
"""

import io
import os
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import time
import urllib.parse

SUFFIXES = ("", "-wal", "-journal")
READY = b"Application startup complete"
BOUND = b"Uvicorn running on"


def prepare(clean: str, trial: str, python: str, stock: str, keeper: str) -> int:
    """A database from the application's own seed command, made once and copied for each trial."""
    if not os.path.exists(clean):
        os.makedirs(os.path.dirname(clean), exist_ok=True)
        log = os.path.join(os.path.dirname(clean), "initdb.log")
        argv = [sys.executable, "-I", "-c", keeper, "run", log, ""]
        argv += [python, "-m", "app.initdb", "--stock", stock]
        env = {**os.environ, "LASTDROP_DB": clean}
        try:
            done = subprocess.run(argv, env=env, capture_output=True, timeout=30)  # noqa: S603
        except subprocess.TimeoutExpired:
            print("initdb did not finish", file=sys.stderr)
            return 3
        if done.returncode != 0 or not os.path.exists(clean):
            with open(log, "rb") as said:
                tail = said.read()[-600:].decode(errors="replace")
            print("initdb failed:", tail, file=sys.stderr)
            return 3
    os.makedirs(os.path.dirname(trial))
    for suffix in SUFFIXES:
        if os.path.exists(clean + suffix):
            shutil.copyfile(clean + suffix, trial + suffix)
    return copy(trial)


def _files(path: str) -> dict[str, bytes]:
    found = {}
    for suffix in SUFFIXES:
        try:
            with open(path + suffix, "rb") as source:
                found[suffix] = source.read()
        except FileNotFoundError:
            continue
    return found


def copy(path: str) -> int:
    """Two equal reads in a row mean that nothing was written in between."""
    before = _files(path)
    for _ in range(50):
        time.sleep(0.01)
        files = _files(path)
        if files == before and "" in files:
            break
        before = files
    else:
        return 4
    with tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as out:
        for suffix, data in files.items():
            entry = tarfile.TarInfo("lastdrop.db" + suffix)
            entry.size = len(data)
            out.addfile(entry, io.BytesIO(data))
    return 0


def _listening(port: int) -> set[str]:
    """Inodes of the sockets that accept connections on this port, whoever owns them."""
    found = set()
    for table in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            with open(table) as rows:
                for row in list(rows)[1:]:
                    cells = row.split()
                    if cells[3] == "0A" and int(cells[1].rsplit(":", 1)[1], 16) == port:
                        found.add(cells[9])
        except OSError:
            continue
    return found


def _held_by(marker: str) -> set[str]:
    """Inodes of the sockets held by processes that inherited our marker."""
    found = set()
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            with open(f"/proc/{pid}/environ", "rb") as env:
                if marker.encode() not in env.read().split(b"\0"):
                    continue
            for fd in os.listdir(f"/proc/{pid}/fd"):
                if held := re.match(r"socket:\[(\d+)\]", os.readlink(f"/proc/{pid}/fd/{fd}")):
                    found.add(held.group(1))
        except OSError:
            continue
    return found


def taken(port: str) -> int:
    """5 when somebody listens on the port, 0 when it is free."""
    return 5 if _listening(int(port)) else 0


def ready(path: str, workers: str, port: str, marker: str, seconds: str) -> int:
    """Uvicorn reports a worker before the port is bound, so the log alone proves nothing."""
    deadline = time.monotonic() + float(seconds)
    seen = False
    while time.monotonic() < deadline:
        try:
            with open(path, "rb") as source:
                log = source.read()
        except FileNotFoundError:
            log = b""
        if b"address already in use" in log.lower():
            # Only words so far, and the shop can print them too.
            return taken(port) or 4
        if BOUND in log and log.count(READY) >= int(workers):
            seen = True
            if open_sockets := _listening(int(port)):
                return 0 if open_sockets <= _held_by(marker) else 5
        time.sleep(0.05)
    return 6 if seen else 4


def reach(address: str, count: str) -> int:
    """Opens many connections to the authoriser at once and wants its own answer on each.

    The path names no channel, so nothing of this shows in the trial's ledger.
    """
    url = urllib.parse.urlsplit(address)
    links, answered = [], 0
    try:
        for _ in range(int(count)):
            link = socket.create_connection((url.hostname, url.port or 80), timeout=3)
            links.append(link)
            link.sendall(b"GET /reach HTTP/1.1\r\nHost: authoriser\r\n")
        for link in links:
            link.sendall(b"\r\n")
        for link in links:
            said = b""
            while part := link.recv(4096):
                said += part
            answered += b'{"error": "not_found"}' in said
    except OSError as error:
        print(error, file=sys.stderr)
    finally:
        for link in links:
            link.close()
    print(f"{answered} of {count} connections were answered", file=sys.stderr)
    return 0 if answered == int(count) else 7


if __name__ == "__main__":
    step, *arguments = sys.argv[1:]
    if step == "prepare":
        sys.exit(prepare(*arguments))
    if step == "reach":
        sys.exit(reach(*arguments))
    if step == "taken":
        sys.exit(taken(*arguments))
    sys.exit(copy(*arguments) if step == "copy" else ready(*arguments))
