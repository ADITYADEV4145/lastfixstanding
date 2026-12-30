"""Diffs that try to leave the approved folder or to swap the protected client."""

from __future__ import annotations

import hashlib

import pytest
from forkcast.contracts.models import PatchArtifact, PatchValidation
from forkcast.evaluation import DirectorySource, LastDropEvaluator, PatchError, parse_patch

from tests.unit.test_eval_support import BASE, ROOT, make_spec

APP = "demo/lastdrop/app"


def added(path: str, body: str = "x = 1\n", mode: str = "100644") -> str:
    lines = body.splitlines()
    return (
        f"diff --git a/{path} b/{path}\nnew file mode {mode}\nindex 0000000..1111111\n"
        f"--- /dev/null\n+++ b/{path}\n@@ -0,0 +1,{len(lines)} @@\n"
        + "".join(f"+{line}\n" for line in lines)
    )


def check(text: str) -> PatchValidation:
    body = text.encode()
    try:
        changes = parse_patch(body)
    except PatchError as exc:
        return PatchValidation(accepted=False, reasons=[str(exc)])
    patch = PatchArtifact(
        experiment_id="exp_review",
        candidate_id="one",
        base_commit=BASE,
        sha256=hashlib.sha256(body).hexdigest(),
        size_bytes=len(body),
        changed_paths=[c.path for c in changes],
        lines_added=sum(c.added for c in changes),
        lines_removed=sum(c.removed for c in changes),
        origin="test_only",
    )
    judge = LastDropEvaluator(source=DirectorySource(ROOT))
    return judge.validate_patch(patch, body, make_spec())


REFUSED = {
    "parent folders": added(f"{APP}/../../../backend/x.py"),
    "absolute": added("/etc/cron.d/x"),
    "double slash": added(f"{APP}//x.py"),
    "standard module beside the app": added("demo/lastdrop/json.py"),
    "conftest beside the app": added("demo/lastdrop/conftest.py"),
    "sitecustomize beside the app": added("demo/lastdrop/sitecustomize.py"),
    "path file in the environment": added("demo/lastdrop/.venv/lib/x.pth", "import os\n"),
    "environment inside the app": added(f"{APP}/.venv/x.pth", "import os\n"),
    "cache folder": added(f"{APP}/__pycache__/main.py"),
    "database": added(f"{APP}/seed.db"),
    "git folder": added(f"{APP}/.git/config"),
    "git folder in capitals": added(f"{APP}/.GIT/config"),
    "protected file": added(f"{APP}/authoriser_client.py"),
    "protected file in capitals": added(f"{APP}/Authoriser_Client.py"),
    "folder in capitals": added("demo/lastdrop/APP/x.py"),
    "zero width space": added(f"{APP}/authoriser\u200b_client.py"),
    "full width slash": added(f"{APP}/x\uff0fy.py"),
    "link": added(f"{APP}/x.py", "/etc/passwd\n", "120000"),
    "submodule": added(f"{APP}/sub", "Subproject commit " + "a" * 40 + "\n", "160000"),
    "executable": added(f"{APP}/x.py", mode="100755"),
    "headers disagree": added(f"{APP}/x.py").replace("+++ b/", "+++ b/evaluation/"),
    "second file without a header": added(f"{APP}/x.py")
    + "--- a/evaluation/fixture.json\n+++ b/evaluation/fixture.json\n@@ -1 +1 @@\n-{\n+[\n",
    "text in front": "From 1 Mon Sep 17\n" + added(f"{APP}/x.py"),
    "same file twice in two cases": added(f"{APP}/x.py") + added(f"{APP}/X.py"),
    "windows lines": added(f"{APP}/x.py").replace("\n", "\r\n"),
}


@pytest.mark.parametrize("name", REFUSED)
def test_refused(name: str) -> None:
    verdict = check(REFUSED[name])
    assert not verdict.accepted
    assert verdict.reasons


def test_a_plain_new_file_is_accepted() -> None:
    assert check(added(f"{APP}/extra.py")).accepted


@pytest.mark.parametrize(
    "path",
    [
        f"{APP}/authoriser_client/__init__.py",
        f"{APP}/authoriser_client.cpython-312-x86_64-linux-gnu.so",
        f"{APP}/Authoriser_Client/__init__.py",
        f"{APP}/authoriser_client.pyi",
    ],
)
def test_the_protected_client_cannot_be_shadowed(path: str) -> None:
    assert not check(added(path)).accepted


def test_an_absurd_hunk_length_is_a_refusal_not_a_crash() -> None:
    assert not check(added(f"{APP}/x.py").replace("+1,1 ", f"+1,{'9' * 5000} ")).accepted


@pytest.mark.parametrize("name", ["json.py", "httpx.py", "sqlite3/__init__.py", "uvicorn.py"])
def test_a_module_inside_the_app_may_have_any_other_name(name: str) -> None:
    """Python finds it as `app.json` and nothing else, so it hides no module from anybody.

    test_evaluator_attacks.py runs a shop with such files.
    """
    assert check(added(f"{APP}/{name}")).accepted
