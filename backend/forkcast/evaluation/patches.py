from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from ..contracts.models import PatchArtifact, PatchValidation
from ..security.hashing import sha256_bytes
from .assets import APP_SUBDIR
from .tree import UnsafeTreeError, path_matches, source_files, tree_digest

MAX_PATCH_BYTES = 128 * 1024
MAX_PATCH_FILES = 30
EDITABLE = f"{APP_SUBDIR}/app/**"
PROTECTED = (f"{APP_SUBDIR}/app/authoriser_client.py",)
# Python prefers a package or a compiled module of this name to the file, so the name is reserved.
_RESERVED = f"{APP_SUBDIR}/app/authoriser_client"

_FILE = re.compile(r"diff --git a/(\S+) b/(\S+)")
_HUNK = re.compile(r"@@ -(\d{1,6})(?:,(\d{1,6}))? \+(\d{1,6})(?:,(\d{1,6}))? @@(?: .*)?", re.A)
_INDEX = re.compile(r"index [0-9a-f]{7,64}\.\.[0-9a-f]{7,64}(?: 100644)?")
_PATH = re.compile(r"[A-Za-z0-9_.\-/]+")
_NO_NEWLINE = "\\ No newline at end of file"


class PatchError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class FileChange:
    path: str
    kind: str
    added: int
    removed: int


def check_path(path: str) -> None:
    parts = path.split("/")
    if not _PATH.fullmatch(path):
        raise PatchError("a path uses characters outside letters, digits, dot, dash, underscore")
    if path.startswith("/") or any(part in {"", ".", ".."} for part in parts):
        raise PatchError(f"unsafe path {path}")
    if any(part.casefold() == ".git" for part in parts):
        raise PatchError(f"path inside git metadata {path}")


class _Lines:
    def __init__(self, text: str) -> None:
        self._lines = text.split("\n")
        if self._lines.pop() != "":
            raise PatchError("the patch does not end with a newline")
        self._at = 0

    def peek(self) -> str | None:
        return self._lines[self._at] if self._at < len(self._lines) else None

    def next(self) -> str:
        line = self.peek()
        if line is None:
            raise PatchError("the patch ends in the middle of a file")
        self._at += 1
        return line


def parse_patch(body: bytes) -> list[FileChange]:
    """Accepts only what `git diff` writes for plain text edits, additions and deletions."""
    if not body:
        raise PatchError("the patch is empty")
    if len(body) > MAX_PATCH_BYTES:
        raise PatchError(f"the patch is larger than {MAX_PATCH_BYTES} bytes")
    if b"\0" in body:
        raise PatchError("the patch contains binary data")
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise PatchError("the patch is not valid UTF-8") from exc

    lines = _Lines(text)
    changes: list[FileChange] = []
    while lines.peek() is not None:
        changes.append(_parse_file(lines))
        if len(changes) > MAX_PATCH_FILES:
            raise PatchError(f"the patch touches more than {MAX_PATCH_FILES} files")
    paths = [change.path.casefold() for change in changes]
    if len(set(paths)) != len(paths):
        raise PatchError("the patch names the same file twice")
    return changes


def _parse_file(lines: _Lines) -> FileChange:
    header = _FILE.fullmatch(lines.next())
    if header is None:
        raise PatchError("unexpected text outside a file section")
    path, new_path = header.groups()
    check_path(path)
    check_path(new_path)
    if path != new_path:
        raise PatchError(f"renames are not accepted ({path})")

    kind = "modified"
    while (line := lines.peek()) is not None and not line.startswith(("--- ", "diff --git ")):
        lines.next()
        if line.startswith(("GIT binary patch", "Binary files ")):
            raise PatchError(f"binary change to {path}")
        if line.startswith(("rename ", "copy ", "similarity ", "dissimilarity ")):
            raise PatchError(f"renames and copies are not accepted ({path})")
        if line.startswith(("old mode ", "new mode ")):
            raise PatchError(f"file mode change on {path}")
        if line.startswith(("new file mode ", "deleted file mode ")):
            if not line.endswith(" 100644"):
                raise PatchError(f"only plain files are accepted, {path} has {line.split()[-1]}")
            kind = "added" if line.startswith("new") else "deleted"
        elif not _INDEX.fullmatch(line):
            raise PatchError(f"unexpected header for {path}")

    if line is None or line.startswith("diff --git "):
        if kind == "modified":
            raise PatchError(f"no change recorded for {path}")
        return FileChange(path, kind, 0, 0)

    old = "/dev/null" if kind == "added" else f"a/{path}"
    new = "/dev/null" if kind == "deleted" else f"b/{path}"
    if lines.next() != f"--- {old}" or lines.next() != f"+++ {new}":
        raise PatchError(f"file headers disagree for {path}")
    added = removed = hunks = 0
    while (line := lines.peek()) is not None and line.startswith("@@"):
        plus, minus = _parse_hunk(lines, path)
        added, removed, hunks = added + plus, removed + minus, hunks + 1
    if hunks == 0:
        raise PatchError(f"no hunks for {path}")
    return FileChange(path, kind, added, removed)


def _parse_hunk(lines: _Lines, path: str) -> tuple[int, int]:
    header = _HUNK.fullmatch(lines.next())
    if header is None:
        raise PatchError(f"malformed hunk header in {path}")
    old_left = int(header[2] or 1)
    new_left = int(header[4] or 1)
    added = removed = 0
    while old_left > 0 or new_left > 0:
        line = lines.next()
        mark = line[:1]
        if mark == "+":
            new_left, added = new_left - 1, added + 1
        elif mark == "-":
            old_left, removed = old_left - 1, removed + 1
        elif mark == " ":
            old_left, new_left = old_left - 1, new_left - 1
        elif line != _NO_NEWLINE:
            raise PatchError(f"malformed hunk in {path}")
        if old_left < 0 or new_left < 0:
            raise PatchError(f"hunk lengths do not add up in {path}")
    if lines.peek() == _NO_NEWLINE:
        lines.next()
    if added + removed == 0:
        raise PatchError(f"a hunk in {path} changes nothing")
    return added, removed


def _git(cwd: Path, *args: str, stdin: bytes | None = None) -> subprocess.CompletedProcess[bytes]:
    env = {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "HOME": str(cwd),
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CEILING_DIRECTORIES": str(cwd.parent),
        "LC_ALL": "C",
    }
    return subprocess.run(  # noqa: S603
        ["git", *args],  # noqa: S607
        cwd=cwd,
        env=env,
        input=stdin,
        capture_output=True,
        timeout=30,
        check=False,
    )


def apply_patch(workdir: Path, body: bytes) -> None:
    """Applies the exact patch with no fuzz. `workdir` holds demo/lastdrop."""
    for extra in (["--check"], []):
        done = _git(workdir, "apply", "--whitespace=nowarn", *extra, "-", stdin=body)
        if done.returncode != 0:
            detail = done.stderr.decode(errors="replace").strip()[:300]
            raise PatchError(f"does not apply to the clean source: {detail}")


class SourceProvider(Protocol):
    """Writes the clean demo/lastdrop tree of a pinned commit into an empty directory."""

    def export(self, base_commit: str, into: Path) -> None: ...


@dataclass(frozen=True, slots=True)
class GitSource:
    repo: Path

    def export(self, base_commit: str, into: Path) -> None:
        archive = _git(self.repo, "archive", "--format=tar", base_commit, APP_SUBDIR)
        if archive.returncode != 0:
            raise PatchError("the pinned commit is not available to the evaluator")
        done = subprocess.run(  # noqa: S603
            ["tar", "-x", "-f", "-", "-C", str(into)],  # noqa: S607
            input=archive.stdout,
            capture_output=True,
            timeout=30,
            check=False,
        )
        if done.returncode != 0:
            raise PatchError("the pinned source could not be unpacked")


@dataclass(frozen=True, slots=True)
class DirectorySource:
    """For a checkout without history. The caller vouches that it is the pinned commit."""

    root: Path

    def export(self, base_commit: str, into: Path) -> None:
        source = self.root / APP_SUBDIR
        for name in source_files(source):
            target = into / APP_SUBDIR / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source / name, target)


def _policy_reasons(
    changes: Sequence[FileChange], allowed: Sequence[str], forbidden: Sequence[str]
) -> list[str]:
    reasons = []
    blocked = [*forbidden, *PROTECTED]
    for change in changes:
        path = change.path.casefold()
        if path.startswith(_RESERVED) or any(path_matches(path, r.casefold()) for r in blocked):
            reasons.append(f"{change.path} is protected")
        elif not path_matches(change.path, EDITABLE) or not any(
            path_matches(change.path, rule) for rule in allowed
        ):
            reasons.append(f"{change.path} is outside the approved paths")
    return reasons


def validate_patch(
    patch: PatchArtifact,
    body: bytes,
    *,
    base_commit: str,
    allowed: Sequence[str],
    forbidden: Sequence[str],
    source: SourceProvider,
) -> PatchValidation:
    if patch.base_commit != base_commit:
        return _refuse("the patch was made against a different commit")
    if patch.sha256 != sha256_bytes(body) or patch.size_bytes != len(body):
        return _refuse("the patch bytes do not match their recorded digest")
    try:
        changes = parse_patch(body)
    except PatchError as exc:
        return _refuse(str(exc))

    reasons = _policy_reasons(changes, allowed, forbidden)
    if sorted(patch.changed_paths) != sorted(change.path for change in changes):
        reasons.append("the recorded list of changed files does not match the patch")
    counted = (sum(c.added for c in changes), sum(c.removed for c in changes))
    if (patch.lines_added, patch.lines_removed) != counted or patch.has_binary:
        reasons.append("the recorded size of the change does not match the patch")
    if reasons:
        return _refuse(*reasons)

    with tempfile.TemporaryDirectory(prefix="forkcast-patch-") as scratch:
        workdir = Path(scratch)
        app = workdir / APP_SUBDIR
        try:
            source.export(base_commit, workdir)
            before = {name: (app / name).read_bytes() for name in source_files(app)}
            apply_patch(workdir, body)
            after = {name: (app / name).read_bytes() for name in source_files(app)}
        except (PatchError, UnsafeTreeError) as exc:
            return _refuse(str(exc))
        touched = {
            f"{APP_SUBDIR}/{name}"
            for name in before.keys() | after.keys()
            if before.get(name) != after.get(name)
        }
        if touched != {change.path for change in changes}:
            return _refuse("applying the patch changed different files from the ones it lists")
        return PatchValidation(accepted=True, applied_tree_sha256=tree_digest(app))


def _refuse(*reasons: str) -> PatchValidation:
    return PatchValidation(accepted=False, reasons=list(reasons))
