from __future__ import annotations

import json
from pathlib import Path

import pytest
from forkcast.artifacts.demo import NotPublishable, read_demo_report, write_demo_report
from forkcast.artifacts.files import ArtifactError, ArtifactFiles
from forkcast.contracts import models as m
from forkcast.contracts.interfaces import EngineError
from forkcast.security.hashing import sha256_bytes
from pydantic import ValidationError
from test_orchestrator_support import FakeAgent, Lab, writes


def test_files_are_checked_on_the_way_back(tmp_path: Path) -> None:
    files = ArtifactFiles(tmp_path)
    experiment_id = m.new_id("exp")
    ref = files.write(
        experiment_id, kind="patch", filename="a.patch", media_type="text/x-diff", body=b"hello"
    )
    assert files.read(ref) == b"hello"
    stored = tmp_path / experiment_id / ref.artifact_id
    stored.write_bytes(b"changed")
    with pytest.raises(ArtifactError, match="does not match"):
        files.read(ref)
    stored.unlink()
    with pytest.raises(ArtifactError, match="missing"):
        files.read(ref)


@pytest.mark.parametrize("name", ["../x", "/etc/passwd", "", ".hidden", "a/b"])
def test_unsafe_names(tmp_path: Path, name: str) -> None:
    files = ArtifactFiles(tmp_path)
    with pytest.raises(ValidationError):
        files.write(m.new_id("exp"), kind="log", filename=name, media_type="text/plain", body=b"")
    with pytest.raises(ArtifactError):
        files.write("../../etc", kind="log", filename="x", media_type="text/plain", body=b"")
    assert list(tmp_path.iterdir()) == []


async def test_a_damaged_artifact_is_an_error_not_a_download(tmp_path: Path) -> None:
    lab = Lab(tmp_path)
    view = await lab.finished()
    ref = view.artifacts[0]
    (lab.data / "artifacts" / ref.experiment_id / ref.artifact_id).write_bytes(b"x")
    with pytest.raises(EngineError) as caught:
        await lab.engine.read_artifact(ref.experiment_id, ref.artifact_id)
    assert caught.value.code == "artifact_damaged"


async def test_publishing_is_explicit_and_sanitised(tmp_path: Path) -> None:
    lab = Lab(tmp_path)
    lab.agent.log = "saw /root/.config/key and /home/someone/x, Cookie: a=b, me@example.com"
    box = m.ConnectorEvidence(
        provider="box",
        operation="upload",
        status_code=201,
        outcome="ok",
        resource_id="private-file-9",
        via="test_double",
    )
    view = await lab.finished()
    experiment_id = view.spec.experiment_id
    lab.engine.record_evidence(box, experiment_id)
    assert await lab.engine.latest_demo() is None, "finishing an experiment publishes nothing"

    for confirm, allow_fake in ((False, True), (True, False)):
        with pytest.raises(EngineError) as caught:
            await lab.engine.publish_demo(
                experiment_id, "b" * 40, confirm=confirm, allow_fake=allow_fake
            )
        assert caught.value.code == "not_publishable"
    assert await lab.engine.latest_demo() is None

    await lab.engine.publish_demo(experiment_id, "b" * 40, confirm=True, allow_fake=True)
    report = await lab.engine.latest_demo()
    assert report is not None and report.is_replay
    text = report.model_dump_json()
    for private in ("/root/", "/home/", "example.com", "a=b", "private-file-9"):
        assert private not in text
    assert report.experiment.decision == view.decision
    assert [e.provider for e in report.experiment.connector_evidence] == ["box"]
    assert len(report.events) == lab.engine.store.last_seq(experiment_id)
    assert report.experiment.spec.mode is m.ExecutionMode.FAKE


async def test_the_public_report_shows_the_patches_it_lists(tmp_path: Path) -> None:
    private = "# atomic, see /home/someone/notes and token ghp_" + "a" * 30 + "\n"
    lab = Lab(tmp_path, agent=FakeAgent(writes("# mutex\n"), writes(private)))
    view = await lab.finished()
    report = await lab.engine.demo_report(view.spec.experiment_id, "b" * 40)
    assert report.experiment.patches == view.patches
    texts = {t.candidate_id: t for t in report.patch_texts}
    assert {t.patch_id for t in report.patch_texts} == {p.patch_id for p in view.patches}
    plain, hidden = texts["conditional-stock-update"], texts["in-process-mutex"]
    assert sha256_bytes(plain.text.encode()) == plain.sha256
    assert "+# atomic, see [path] and token [redacted]" in hidden.text
    assert hidden.sha256 == next(p.sha256 for p in view.patches if p.patch_id == hidden.patch_id)


async def test_a_long_patch_is_shown_whole_or_not_at_all(tmp_path: Path) -> None:
    lines = "".join(f"# atomic {n}\n" for n in range(4_000))
    lab = Lab(tmp_path, agent=FakeAgent(writes(lines), writes(lines * 5)))
    view = await lab.finished()
    report = await lab.engine.demo_report(view.spec.experiment_id, "b" * 40)
    assert [t.candidate_id for t in report.patch_texts] == ["conditional-stock-update"]
    assert report.patch_texts[0].text.startswith("diff --git")
    assert report.patch_texts[0].text.endswith("+# atomic 3999\n")


async def test_unfinished_experiments_cannot_be_published(tmp_path: Path) -> None:
    lab = Lab(tmp_path)
    experiment_id = await lab.approved()
    with pytest.raises(EngineError):
        await lab.engine.publish_demo(experiment_id, "b" * 40, confirm=True, allow_fake=True)


async def test_a_stale_public_file_is_ignored(tmp_path: Path) -> None:
    lab = Lab(tmp_path)
    view = await lab.finished()
    report = await lab.engine.demo_report(view.spec.experiment_id, "b" * 40)
    path = tmp_path / "demo.json"
    with pytest.raises(NotPublishable):
        write_demo_report(report, path, confirm=False)
    write_demo_report(report, path, confirm=True, allow_fake=True)
    assert read_demo_report(path) == report
    broken = json.loads(path.read_text())
    broken["surprise"] = 1
    path.write_text(json.dumps(broken))
    assert read_demo_report(path) is None
