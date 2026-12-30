from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

import pytest

from tests.unit.test_eval_support import ROOT

spec = importlib.util.spec_from_file_location("renamer", ROOT / "scripts" / "rename_product.py")
assert spec is not None and spec.loader is not None
renamer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(renamer)

SHOWN = 'Forkcast runs. Ask Forkcast\'s owner, "Forkcast", <title>Forkcast</title>\n'
KEPT = """\
from forkcast.api import ForkcastEngine, ForkcastEvent
FORKCAST_MODE=local  # forkcast-hub, x-forkcast-request, Forkcast_Master_Prompt.md
https://github.com/someone/Forkcast Forkcast.git forkcast@Forkcast
"""


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    (tmp_path / "docs").mkdir()
    (tmp_path / "page.md").write_text(SHOWN + KEPT)
    (tmp_path / "docs" / "FORKCAST_SPEC.md").write_text(SHOWN)
    (tmp_path / "picture.png").write_bytes(b"\x89PNG\0 Forkcast ")
    for command in (["init", "-q"], ["add", "."]):
        subprocess.run(["git", "-C", str(tmp_path), *command], check=True)  # noqa: S603, S607
    (tmp_path / "not-tracked.md").write_text(SHOWN)
    return tmp_path


def test_only_shown_names_change(repo: Path) -> None:
    before = {p: p.read_bytes() for p in repo.rglob("*.*") if p.is_file() and ".git" not in p.parts}
    assert renamer.rename(repo, "Forkcast", "New Name", write=False) == {"page.md": 4}
    assert {p: p.read_bytes() for p in before} == before

    assert renamer.rename(repo, "Forkcast", "New Name", write=True) == {"page.md": 4}
    page = (repo / "page.md").read_text()
    assert page == SHOWN.replace("Forkcast", "New Name") + KEPT
    assert all(p.read_bytes() == raw for p, raw in before.items() if p.name != "page.md")
    assert renamer.rename(repo, "Forkcast", "New Name", write=True) == {}


@pytest.mark.parametrize("name", ['Quote"', "<b>", "", "x", "a/b", "line\nbreak"])
def test_names_that_would_break_code_are_refused(name: str) -> None:
    assert renamer.main(["Forkcast", name, "--dry-run"]) == 2


def test_it_finds_the_places_of_this_repository(capsys: pytest.CaptureFixture[str]) -> None:
    name = (ROOT / "README.md").read_text().splitlines()[0].removeprefix("# ")
    assert renamer.main([name, "Other", "--dry-run"]) == 0
    shown = capsys.readouterr().out
    assert " README.md" in shown and "would change" in shown
    assert "FORKCAST_SPEC" not in shown
