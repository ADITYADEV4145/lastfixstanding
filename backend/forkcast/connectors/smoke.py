"""Checks one real connector from inside the controller Sprite.

python -m forkcast.connectors.smoke github --issue 1 --commit SHA
python -m forkcast.connectors.smoke box [--yes]
python -m forkcast.connectors.smoke pinecone --database PATH [--yes] [--create-index]
python -m forkcast.connectors.smoke deepgram --clip clip.wav --yes
python -m forkcast.connectors.smoke model --kind claude
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sqlite3
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path

import httpx

from ..contracts.interfaces import EngineError
from ..contracts.models import ConnectorEvidence, ExecutionMode, FailureMatch, FailureRecord, utcnow
from .composition import ConnectorConfig, ConnectorSet, build_connectors
from .gateway import ConnectorError, ConnectorFinder
from .model import KINDS
from .pinecone import create_dense_index
from .requirements import read_requirements

Say = Callable[[str], None]

PLANS = {
    "github": "Reads the approved repository, one issue and one commit. Writes nothing.",
    "box": (
        "Reads the requirements file. With --yes it also makes a new folder in the approved "
        "folder, puts one small text file in it and reads it back. Nothing is replaced or deleted."
    ),
    "pinecone": (
        "Checks the index. With --yes it stores the newest verified failure from --database and "
        "searches until it is found. That uses embedding tokens and writes one vector. "
        "--create-index first makes the index."
    ),
    "deepgram": "Sends one short clip for transcription. Deepgram bills it, so it needs --yes.",
    "model": "Asks for the list of models. This uses no tokens.",
}


class _NoMemory:
    async def save(self, record: FailureRecord) -> None:
        return None

    async def search(self, project_id: str, text: str, limit: int = 5) -> list[FailureMatch]:
        return []

    async def list_records(self, project_id: str) -> list[FailureRecord]:
        return []


def connectors(
    config: ConnectorConfig,
    record: Callable[[ConnectorEvidence], None],
    *,
    mode: ExecutionMode = ExecutionMode.SPRITES,
    transport: httpx.AsyncBaseTransport | None = None,
) -> ConnectorSet:
    return build_connectors(
        config, record=record, local_memory=_NoMemory(), mode=mode, transport=transport
    )


def _missing(what: str) -> ConnectorError:
    return ConnectorError("not_configured", f"Set {what} first. See docs/CONNECTORS.md.", 409)


def newest_failure(database: Path) -> FailureRecord:
    """Read-only, so it is safe beside a running controller."""
    try:
        with sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True) as db:
            rows = db.execute("SELECT body FROM failure_records").fetchall()
    except sqlite3.Error as exc:
        raise ConnectorError("no_failure", "The database could not be read.", 409) from exc
    records = [FailureRecord.model_validate_json(row[0]) for row in rows]
    verified = [r for r in records if r.verified]
    if not verified:
        raise ConnectorError(
            "no_failure",
            "There is no verified failure yet. Run an experiment first, because this check "
            "does not invent one.",
            409,
        )
    return max(verified, key=lambda r: r.created_at)


async def check_github(
    parts: ConnectorSet, say: Say, *, issue: int | None = None, commit: str | None = None
) -> None:
    if parts.github is None:
        raise _missing("FORKCAST_GITHUB_REPO")
    info = await parts.github.repository()
    say(f"Repository {info.full_name}, default branch {info.default_branch}")
    if issue is not None:
        owner, _, name = info.full_name.partition("/")
        found = await parts.github.fetch_issue(owner, name, issue)
        say(f"Issue #{found.number}: {found.title}")
    if commit is not None:
        say(f"Commit {(await parts.github.verify_commit(commit)).sha} exists")


async def check_box(
    parts: ConnectorSet, say: Say, *, file_id: str | None = None, write: bool = False
) -> None:
    if parts.box is None:
        raise _missing("FORKCAST_BOX_FOLDER_ID")
    if file_id is not None:
        document = await parts.box.read_document(file_id)
        proposal = read_requirements(document)
        say(f"Read {document.name}, sha256 {document.sha256}")
        say(f"{len(proposal.items)} usable rules, {len(proposal.ignored)} ignored entries")
    if write:
        folder, name = await parts.box.create_subfolder(f"forkcast-check-{utcnow():%Y%m%d-%H%M%S}")
        body = b"Written by the Forkcast connector check. It can be deleted.\n"
        done = await parts.box.upload(folder, "check.txt", body, "text/plain")
        say(f"Stored {name}/{done.name} and read it back, sha256 {done.sha256}")


async def check_pinecone(
    parts: ConnectorSet,
    say: Say,
    *,
    failure: FailureRecord | None = None,
    create: bool = False,
    cloud: str = "aws",
    region: str = "us-east-1",
    patience_s: float = 90,
    pause_s: float = 5,
) -> None:
    index = parts.pinecone
    if index is None:
        raise _missing("FORKCAST_PINECONE_INDEX and FORKCAST_PINECONE_INDEX_PATH")
    if create:
        gateway = parts.gateways["pinecone"]
        await create_dense_index(gateway, index.settings, cloud=cloud, region=region)
        say(f"Created the index {index.settings.index}")
    until = time.monotonic() + patience_s
    while True:
        try:
            info = await index.check()
            break
        except ConnectorError as exc:
            if exc.code != "index_not_ready" or time.monotonic() > until:
                raise
        await asyncio.sleep(pause_s)
    say(f"Index has {info.dimension} dimensions, metric {info.metric}")
    if failure is None:
        return
    saved = await index.save(failure)
    say(f"Stored {saved.failure_id} from experiment {saved.experiment_id}")
    question = f"{saved.invariant.value.replace('_', ' ')} under load: {saved.observed}"
    until = time.monotonic() + patience_s
    while True:
        found = await index.search(saved.project_id, question, 10, distinct=False)
        match = next((m for m in found if m.record.failure_id == saved.failure_id), None)
        if match is not None:
            say(f"Found it again by meaning, similarity {match.score}")
            return
        if time.monotonic() > until:
            raise ConnectorError("not_found", "The stored failure did not become searchable.", 504)
        await asyncio.sleep(pause_s)


async def _check(args: argparse.Namespace, say: Say) -> None:
    failure = None
    if args.provider == "pinecone" and args.yes:
        if args.database is not None:
            failure = newest_failure(args.database)
        elif not args.create_index:
            raise ConnectorError("no_failure", "--yes also needs --database.", 409)
    config = ConnectorConfig.from_env()

    def show(evidence: ConnectorEvidence) -> None:
        say("receipt " + json.dumps(evidence.model_dump(mode="json"), sort_keys=True))

    parts = connectors(config, show, mode=failure.mode if failure else ExecutionMode.SPRITES)
    if args.provider != "model":
        found = await ConnectorFinder(config.sprite_env).find(args.provider)
        say(f"Lookup: {found.match}. {found.detail}")
        for label, value in (
            ("Next step", found.next_step),
            ("Manage", found.manage_url),
            ("Usage", found.usage_snippet),
        ):
            if value:
                say(f"{label}: {value}")
    if args.provider == "github":
        await check_github(parts, say, issue=args.issue, commit=args.commit)
    elif args.provider == "box":
        await check_box(parts, say, file_id=config.box_requirements_file_id, write=args.yes)
    elif args.provider == "pinecone":
        await check_pinecone(
            parts,
            say,
            failure=failure,
            create=args.create_index and args.yes,
            cloud=args.cloud,
            region=args.region,
        )
    elif args.provider == "deepgram":
        if parts.transcriber is None:
            raise _missing("FORKCAST_DEEPGRAM=on")
        if args.clip is None or not args.yes:
            raise ConnectorError("needs_yes", "This needs --clip and --yes.", 409)
        heard = await parts.transcriber.transcribe(args.clip.read_bytes())
        say(f"{heard.seconds} s: {heard.text}")
    else:
        kind = args.kind or config.model_kind
        if kind is None:
            raise _missing("--kind or FORKCAST_MODEL_KIND")
        endpoint = await parts.model.model_endpoint(kind)
        say(f"{endpoint.kind} through {endpoint.connector}, needs {', '.join(endpoint.env)}")
        if not endpoint.confirmed:
            say("Fly.io's pages do not confirm this base URL. Watch the first call.")
        await parts.model.test(kind)


def main(argv: Sequence[str] | None = None, say: Say = print) -> int:
    parser = argparse.ArgumentParser(prog="python -m forkcast.connectors.smoke")
    parser.add_argument("provider", choices=sorted(PLANS))
    parser.add_argument("--yes", action="store_true", help="allow writes and billed calls")
    parser.add_argument("--issue", type=int)
    parser.add_argument("--commit")
    parser.add_argument("--database", type=Path)
    parser.add_argument("--create-index", action="store_true")
    parser.add_argument("--cloud", default="aws")
    parser.add_argument("--region", default="us-east-1")
    parser.add_argument("--clip", type=Path)
    parser.add_argument("--kind", choices=KINDS)
    args = parser.parse_args(argv)
    say(PLANS[args.provider])
    try:
        asyncio.run(_check(args, say))
    except EngineError as exc:
        print(f"Stopped: {exc.message}", file=sys.stderr)
        return 1
    except (OSError, ValueError) as exc:
        print(f"Stopped: {type(exc).__name__}, check the settings.", file=sys.stderr)
        return 2
    say("Done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
