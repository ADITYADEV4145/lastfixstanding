from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from forkcast.evaluation import DirectorySource, GitSource, PatchError, parse_patch, tree_digest
from forkcast.evaluation.patches import MAX_PATCH_BYTES
from forkcast.evaluation.tree import path_matches

from tests.unit.test_eval_support import MAIN, REFERENCE, ROOT, evaluator, make_patch, make_spec

GOOD = (REFERENCE / "process-local-lock.patch").read_bytes()
CLIENT = "demo/lastdrop/app/authoriser_client.py"


def section(path: str, *, header: str = "", old: str | None = None, new: str | None = None) -> str:
    return (
        f"diff --git a/{path} b/{path}\n{header}"
        f"--- {old or f'a/{path}'}\n+++ {new or f'b/{path}'}\n@@ -1 +1 @@\n-import a\n+import b\n"
    )


def added(path: str, mode: str = "100644") -> str:
    return (
        f"diff --git a/{path} b/{path}\nnew file mode {mode}\n"
        f"--- /dev/null\n+++ b/{path}\n@@ -0,0 +1 @@\n+x = 1\n"
    )


def refusal(body: str | bytes, **changes: object) -> str:
    raw = body.encode() if isinstance(body, str) else body
    checked = evaluator().validate_patch(make_patch(raw, **changes), raw, make_spec())
    assert not checked.accepted
    assert checked.applied_tree_sha256 is None
    return "; ".join(checked.reasons)


def test_real_patch_is_accepted_with_the_tree_it_produces(tmp_path: Path) -> None:
    checked = evaluator().validate_patch(make_patch(GOOD), GOOD, make_spec())
    assert checked.accepted, checked.reasons
    DirectorySource(ROOT).export("", tmp_path)
    clean = tree_digest(tmp_path / "demo/lastdrop")
    subprocess.run(["/usr/bin/git", "apply", "-"], cwd=tmp_path, input=GOOD, check=True)
    assert checked.applied_tree_sha256 == tree_digest(tmp_path / "demo/lastdrop") != clean


def test_new_file_and_deletion_are_ordinary_changes() -> None:
    body = added("demo/lastdrop/app/locks.py").encode()
    assert evaluator().validate_patch(make_patch(body), body, make_spec()).accepted
    source = (ROOT / "demo/lastdrop/app/initdb.py").read_text().splitlines()
    removal = (
        "diff --git a/demo/lastdrop/app/initdb.py b/demo/lastdrop/app/initdb.py\n"
        "deleted file mode 100644\n--- a/demo/lastdrop/app/initdb.py\n+++ /dev/null\n"
        f"@@ -1,{len(source)} +0,0 @@\n" + "".join(f"-{line}\n" for line in source)
    ).encode()
    assert evaluator().validate_patch(make_patch(removal), removal, make_spec()).accepted


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (b"", "empty"),
        (b"hello\n", "unexpected text"),
        (b"diff --git a/x b/x", "newline"),
        (b"\xff\xfe\n", "UTF-8"),
        (b"diff --git a/x b/x\n\0\n", "binary"),
        (b"#" * (MAX_PATCH_BYTES + 1), "larger"),
        (f"diff --git a/{MAIN} b/{MAIN}\nGIT binary patch\nliteral 1\n", "binary"),
        (f"diff --git a/{MAIN} b/{MAIN}\nindex 1234567..1234568\n", "no change"),
        (f"diff --git a/{MAIN} b/{MAIN}\nold mode 100644\nnew mode 100755\n", "mode change"),
        (added("demo/lastdrop/app/link", "120000"), "only plain files"),
        (added("demo/lastdrop/app/sub", "160000"), "only plain files"),
        (added("demo/lastdrop/app/run.py", "100755"), "only plain files"),
        (f"diff --git a/{MAIN} b/demo/lastdrop/app/m.py\nsimilarity index 100%\n", "renames"),
        (section(MAIN, header="rename from a\n"), "renames"),
        (section("../../etc/passwd"), "unsafe path"),
        (section("demo/lastdrop/app/../../../x.py"), "unsafe path"),
        (section("/etc/passwd"), "unsafe path"),
        (section("demo/lastdrop/app/.git/config"), "git metadata"),
        (section(MAIN, old="a/other.py"), "headers disagree"),
        (section(MAIN, new="b/../x"), "headers disagree"),
        (section(MAIN) + section(MAIN), "twice"),
        (section(MAIN) + "+extra\n", "unexpected text"),
        (section(MAIN).replace("@@ -1 +1 @@", "@@ -1,9 +1,9 @@"), "ends in the middle"),
        (section(MAIN).replace("@@ -1 +1 @@", "@@ nonsense @@"), "hunk header"),
        ("\n".join(added(f"demo/lastdrop/app/f{i}.py") for i in range(31)), "unexpected text"),
        ("".join(added(f"demo/lastdrop/app/f{i}.py") for i in range(31)), "more than 30"),
    ],
)
def test_malformed_and_unsafe_patches_are_refused(body: str | bytes, expected: str) -> None:
    assert expected in refusal(body)


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        (CLIENT, "protected"),
        ("demo/lastdrop/app/Authoriser_Client.py", "protected"),
        ("demo/lastdrop/tests/test_shop.py", "outside"),
        ("demo/lastdrop/pyproject.toml", "outside"),
        ("evaluation/authoriser.py", "outside"),
        ("backend/forkcast/evaluation/invariants.py", "outside"),
        ("demo/lastdrop/application/x.py", "outside"),
    ],
)
def test_harness_and_protected_files_cannot_be_touched(path: str, expected: str) -> None:
    assert expected in refusal(added(path))


def test_a_generous_plan_cannot_unlock_the_authoriser_client() -> None:
    spec = make_spec(allowed_paths=["**"], forbidden_paths=[])
    for path in (CLIENT, "evaluation/authoriser.py"):
        body = section(path).encode()
        assert not evaluator().validate_patch(make_patch(body), body, spec).accepted


def test_recorded_metadata_has_to_match_the_bytes() -> None:
    assert "different commit" in refusal(GOOD, base_commit="f" * 40)
    assert "digest" in refusal(GOOD, sha256="0" * 64)
    assert "digest" in refusal(GOOD, size_bytes=1)
    assert "changed files" in refusal(GOOD, changed_paths=["demo/lastdrop/app/store.py"])
    assert "size of the change" in refusal(GOOD, lines_added=1)


def test_a_patch_for_other_source_does_not_apply() -> None:
    assert "does not apply" in refusal(section(MAIN))


def test_unknown_commit_is_refused(tmp_path: Path) -> None:
    with pytest.raises(PatchError, match="not available"):
        GitSource(ROOT).export("f" * 40, tmp_path)


def test_marker_for_a_missing_final_newline_is_understood() -> None:
    body = (
        f"diff --git a/{MAIN} b/{MAIN}\nindex 1234567..1234568 100644\n--- a/{MAIN}\n+++ b/{MAIN}\n"
        "@@ -1 +1 @@\n-a\n\\ No newline at end of file\n+b\n\\ No newline at end of file\n"
    )
    assert [(c.added, c.removed) for c in parse_patch(body.encode())] == [(1, 1)]


def test_path_patterns() -> None:
    assert path_matches("demo/lastdrop/app/a/b.py", "demo/lastdrop/app/**")
    assert not path_matches("demo/lastdrop/app", "demo/lastdrop/app/**")
    assert not path_matches("demo/lastdrop/apple/b.py", "demo/lastdrop/app/**")
    assert path_matches("a/b.py", "a/*.py")
    assert not path_matches("a/c/b.py", "a/*.py")


def test_tree_digest_can_be_reproduced_with_coreutils(tmp_path: Path) -> None:
    DirectorySource(ROOT).export("", tmp_path)
    app = tmp_path / "demo/lastdrop"
    script = "find . -type f | LC_ALL=C sort | xargs sha256sum | sha256sum"
    argv = ["/bin/sh", "-c", script]
    done = subprocess.run(argv, cwd=app, capture_output=True, check=True)  # noqa: S603
    assert done.stdout.decode().split()[0] == tree_digest(app)
    (app / "app/link.py").symlink_to("main.py")
    with pytest.raises(Exception, match="symbolic link"):
        tree_digest(app)
