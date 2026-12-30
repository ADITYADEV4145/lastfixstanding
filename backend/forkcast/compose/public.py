"""The public copy of a finished experiment: export it here, import it on another hub."""

from __future__ import annotations

import shlex
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from pydantic import ValidationError

from ..artifacts.demo import NotPublishable, write_demo_report
from ..contracts.models import DemoReport, ExperimentView
from ..evaluation.assets import REPO_ROOT
from ..orchestrator.engine import ForkcastEngine
from ..rehearsal import NOTICE, is_rehearsal
from ..security.hashing import sha256_bytes
from ..settings import Settings
from .headless import Refused, say
from .parts import head_commit, open_records

MAX_REPORT = 50_000_000
IMPORTED = (
    "This report was imported from a file. Nobody checked that its numbers, its mode and its "
    "authors come from a real run."
)


@contextmanager
def _records(settings: Settings) -> Iterator[ForkcastEngine]:
    """The saved experiments, without starting anything."""
    if not (settings.data_dir / "forkcast.db").is_file():
        raise Refused(f"There are no experiments in {settings.data_dir}. Check --mode.")
    engine = open_records(settings)
    try:
        yield engine
    finally:
        engine.store.close()


def _public_file(settings: Settings) -> Path:
    return settings.data_dir / "public" / "demo.json"


def _refuse_rehearsal(record: ExperimentView | DemoReport, allowed: bool) -> None:
    if not is_rehearsal(record):
        return
    if not allowed:
        raise Refused(
            "This is a rehearsal. Its patches were prepared in advance and not written by a coding "
            "agent during the run. "
            "Add --allow-rehearsal to show it anyway. The page will still say what it is."
        )
    say(f"Rehearsal. {NOTICE}")


async def export_demo(
    settings: Settings, experiment_id: str, *, yes: bool, allow_rehearsal: bool
) -> int:
    commit = head_commit()
    with _records(settings) as engine:
        view = await engine.get(experiment_id)
        _refuse_rehearsal(view, allow_rehearsal)
        report = await engine.demo_report(experiment_id, commit)
        _describe(report)
        if not yes:
            say(f"Without --yes nothing was written. It would go to {_public_file(settings)},")
            say("where everybody who can open this server may read it.")
            return 2
        await engine.publish_demo(experiment_id, commit, confirm=True)
    say(f"Published to {_public_file(settings)}")
    return 0


def import_demo(settings: Settings, source: Path, *, allow_rehearsal: bool) -> int:
    try:
        if source.stat().st_size > MAX_REPORT:
            raise Refused(f"The file is larger than {MAX_REPORT // 1_000_000} MB.")
        raw = source.read_bytes()
        report = DemoReport.model_validate_json(raw)
    except OSError as exc:
        raise Refused("The file could not be read.") from exc
    except ValidationError as exc:
        where = ", ".join(".".join(map(str, e["loc"])) or "file" for e in exc.errors()[:3])
        raise Refused(f"This is not a report of this version. Problems at: {where}") from exc
    _refuse_rehearsal(report, allow_rehearsal)
    _describe(report)
    say(f"The origin was not checked. {IMPORTED}")
    say(f"SHA-256 of the file: {sha256_bytes(raw)}")
    report = _marked(report)
    try:
        write_demo_report(report, _public_file(settings), confirm=True)
    except NotPublishable as exc:
        raise Refused(str(exc)) from exc
    say(f"Published to {_public_file(settings)}")
    return 0


def _marked(report: DemoReport) -> DemoReport:
    """Adds the note to the limits of the decision, which every page shows. Nothing else changes."""
    decision = report.experiment.decision
    if decision is None or IMPORTED in decision.coverage_limits:
        return report
    limits = [*decision.coverage_limits, IMPORTED]
    decision = decision.model_copy(update={"coverage_limits": limits})
    view = report.experiment.model_copy(update={"decision": decision})
    return report.model_copy(update={"experiment": view})


def _describe(report: DemoReport) -> None:
    view = report.experiment
    outcome = view.decision.outcome.value if view.decision else "none"
    say(f"Experiment {view.spec.experiment_id}, mode {view.spec.mode.value}, outcome {outcome}")
    say(f"{len(report.comparison.results)} results and {len(report.events)} events")


async def replay(settings: Settings, experiment_id: str) -> int:
    """Copies the patches out and prints the command that measures them again."""
    with _records(settings) as engine:
        view = await engine.get(experiment_id)
        folder = settings.data_dir / "replay" / experiment_id
        accepted = {
            f"{p.candidate_id}.patch"
            for p in view.patches
            if p.validation and p.validation.accepted
        }
        files = []
        for ref in view.artifacts:
            if ref.kind == "patch" and ref.filename in accepted:
                _, body = await engine.read_artifact(experiment_id, ref.artifact_id)
                folder.mkdir(parents=True, exist_ok=True)
                target = folder / ref.filename
                target.write_bytes(body)
                files.append(str(target.resolve()))
    spec = view.spec
    say("This measures the recorded patches again on this machine, in mode local. No model is")
    say("asked. Times will differ, and verdicts of wrong patches may differ in some trials.")
    say("")
    if head_commit() != spec.base_commit:
        tree = settings.data_dir.resolve() / "replay" / spec.base_commit[:12]
        say("The experiment started from another commit, so check that one out first:")
        say(f"  git -C {REPO_ROOT} worktree add {tree} {spec.base_commit}")
        say(f"  cd {tree}")
        say("")
    say(f"  {_command(spec.trials, files)}")
    say("")
    say(f"The original run used evaluator {spec.evaluator_version}.")
    return 0


def _command(trials: int, files: list[str]) -> str:
    words = ["uv", "run", "python", "-m", "forkcast.evaluation", "--trials", str(trials)]
    return shlex.join([*words, *(["--patch", *files] if files else [])])
