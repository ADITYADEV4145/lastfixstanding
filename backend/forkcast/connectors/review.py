"""The owner's review of the Box requirements file.

python -m forkcast.connectors.review show
python -m forkcast.connectors.review approve --digest DIGEST --by NAME
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Sequence

from ..contracts.interfaces import EngineError
from .composition import ConnectorConfig
from .requirements import RequirementProposal, ReviewedRequirements
from .smoke import connectors


def describe(proposal: RequirementProposal) -> str:
    lines = [
        f"{proposal.name}, version {proposal.version_id}",
        f"sha256 {proposal.sha256}",
        "",
        *[f"  {i.rule}\n    {i.line}: {i.quote}" for i in proposal.items],
        *(["  No usable rule was found."] if not proposal.items else []),
        *([""] if proposal.ignored else []),
        *[f"  Ignored: {reason}" for reason in proposal.ignored],
        "",
        f"Digest to approve: {proposal.digest}",
    ]
    return "\n".join(lines)


async def _run(args: argparse.Namespace, requirements: ReviewedRequirements) -> None:
    if args.command == "show":
        print(describe(await requirements.propose()))
        return
    approval = await requirements.approve(args.digest, args.by)
    print(f"Approved for planning by {approval.approved_by}: {approval.file_sha256}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m forkcast.connectors.review")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("show", help="read the file and show what would be used")
    approve = commands.add_parser("approve", help="allow exactly this version")
    approve.add_argument("--digest", required=True)
    approve.add_argument("--by", required=True)
    args = parser.parse_args(argv)
    requirements = connectors(ConnectorConfig.from_env(), lambda _: None).requirements
    if requirements is None:
        print("No Box requirements file is configured.", file=sys.stderr)
        return 2
    try:
        asyncio.run(_run(args, requirements))
    except EngineError as exc:
        print(exc.message, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
