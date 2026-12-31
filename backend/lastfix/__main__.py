from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
from pathlib import Path
from typing import Any

from .compose import SetupError, doctor, headless, live, passphrase, public, serve
from .compose.headless import Order, Refused
from .contracts.interfaces import EngineError
from .orchestrator.store import StoreError
from .rehearsal import ISSUE_NUMBER
from .settings import Mode, Settings, SettingsError


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    logging.basicConfig(
        level=logging.WARNING,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    if (getattr(args, "mode", None) or os.environ.get("LASTFIX_MODE")) == Mode.SPRITES:
        logging.getLogger("lastfix").setLevel(logging.INFO)
    try:
        return _dispatch(args)
    except SettingsError as exc:
        return _fail("These settings are not right:", *exc.problems)
    except (SetupError, Refused) as exc:
        return _fail(str(exc))
    except EngineError as exc:
        return _fail(f"{exc.message} ({exc.code})")
    except StoreError as exc:
        return _fail(f"The data folder cannot be used: {exc}. Is the server still running?")


def _dispatch(args: argparse.Namespace) -> int:
    if args.command == "hash-passphrase":
        return _hash(from_stdin=args.stdin, invite=args.invite)
    if args.command == "doctor" and args.yes and not args.live:
        raise Refused("--yes belongs to --live. Without it doctor contacts nothing.")
    settings = Settings.from_env(
        os.environ,
        mode=args.mode,
        host=getattr(args, "host", None),
        port=getattr(args, "port", None),
        trials=getattr(args, "trials", None),
        rehearsal_set="no-winner" if getattr(args, "no_winner", False) else None,
    )
    match args.command:
        case "serve":
            return asyncio.run(serve.serve(settings))
        case "doctor" if args.live:
            if settings.mode is not Mode.SPRITES:
                raise Refused("--live checks sprites mode. Set LASTFIX_MODE=sprites.")
            try:
                return 0 if asyncio.run(live.examine_live(settings, yes=args.yes)) else 1
            except asyncio.CancelledError:
                print("Stopped. Its Sprites were removed.", file=sys.stderr)
                return 130
        case "doctor":
            checks = doctor.examine(settings)
            print(doctor.describe(settings, checks))
            return 0 if doctor.ready(checks) else 1
        case "run":
            return asyncio.run(headless.run(settings, _order(args, settings)))
        case "defend":
            return asyncio.run(headless.run(settings, _defence(args, settings)))
        case "publish-title":
            return asyncio.run(
                public.publish_title(settings, yes=args.yes, allow_rehearsal=args.allow_rehearsal)
            )
        case "export-demo":
            return asyncio.run(
                public.export_demo(
                    settings,
                    args.experiment_id,
                    yes=args.yes,
                    allow_rehearsal=args.allow_rehearsal,
                )
            )
        case "import-demo":
            return public.import_demo(settings, args.file, allow_rehearsal=args.allow_rehearsal)
        case _:
            return asyncio.run(public.replay(settings, args.experiment_id))


def _order(args: argparse.Namespace, settings: Settings) -> Order:
    repo = args.repo
    if repo is None:
        if settings.mode is Mode.SPRITES:
            raise Refused("Name the approved repository with --repo OWNER/NAME.")
        repo = "local/lastfix"
    issue = args.issue
    if issue is None and settings.mode is Mode.REHEARSAL:
        issue = ISSUE_NUMBER
    return Order(
        repo=repo,
        revision=args.revision,
        issue=issue,
        goal=args.goal,
        candidates=args.candidates,
        **_limits(args, settings),
    )


def _defence(args: argparse.Namespace, settings: Settings) -> Order:
    return Order(defend=True, challenge=args.challenge, **_limits(args, settings))


def _limits(args: argparse.Namespace, settings: Settings) -> dict[str, Any]:
    on_sprites = settings.mode is Mode.SPRITES
    return {
        "sandboxes": min(args.sandboxes or (2 if on_sprites else 3), settings.max_sandboxes),
        "seconds": args.seconds or (2_400 if on_sprites else 900),
        "model_usd": args.model_usd,
        "approve": args.approve,
    }


def _hash(*, from_stdin: bool, invite: bool) -> int:
    make, name, what = (
        (passphrase.invite_digest, "LASTFIX_INVITE_SHA256", "Invite code")
        if invite
        else (passphrase.digest, "LASTFIX_OWNER_PASSPHRASE_SHA256", "Passphrase")
    )
    phrase = passphrase.read() if from_stdin else passphrase.generate()
    try:
        line = f"{name}={make(phrase)}"
    except ValueError as exc:
        return _fail(str(exc))
    if not from_stdin:
        print(f"{what}, shown only now: {phrase}")
        print("Keep it in your password manager. The server needs only this line:")
    print(line)
    return 0


def _fail(*lines: str) -> int:
    for line in lines:
        print(line, file=sys.stderr)
    return 2


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m lastfix")
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--mode", choices=[m.value for m in Mode], help="instead of LASTFIX_MODE")
    planning = argparse.ArgumentParser(add_help=False)
    planning.add_argument("--trials", type=int, help="trials for each case, 1 to 10")
    planning.add_argument(
        "--no-winner", action="store_true", help="rehearse with three fixes that all fail"
    )

    web = commands.add_parser("serve", parents=[shared, planning], help="serve the API and pages")
    web.add_argument("--host")
    web.add_argument("--port", type=int)

    look = commands.add_parser(
        "doctor", parents=[shared, planning], help="list what this mode needs"
    )
    look.add_argument("--live", action="store_true", help="try the real services, on the hub")
    look.add_argument("--yes", action="store_true", help="let --live use credit")

    phrase = commands.add_parser("hash-passphrase", help="make the owner's passphrase")
    phrase.add_argument("--stdin", action="store_true", help="hash one that you type or pipe in")
    phrase.add_argument(
        "--invite", action="store_true", help="make the code that lets visitors send challenges"
    )

    limits = argparse.ArgumentParser(add_help=False)
    limits.add_argument("--sandboxes", type=int, choices=range(2, 9), metavar="N")
    limits.add_argument("--seconds", type=int, metavar="N", help="time limit in total")
    limits.add_argument("--model-usd", type=float, default=0.0, metavar="USD")
    limits.add_argument("--approve", metavar="DIGEST", help="approve and run the plan shown before")

    once = commands.add_parser(
        "run", parents=[shared, planning, limits], help="run one experiment here"
    )
    once.add_argument("--repo", metavar="OWNER/NAME")
    once.add_argument("--revision", metavar="SHA", help="full commit, default is the current one")
    once.add_argument("--issue", type=int, metavar="N")
    once.add_argument("--goal", default=headless.GOAL)
    once.add_argument("--candidates", type=int, default=2, choices=(1, 2, 3))

    bout = commands.add_parser(
        "defend",
        parents=[shared, planning, limits],
        help="put the champion against one new fix",
        description="Plans a bout: the recorded patch of the champion against one new fix. The "
        "plan is printed and nothing runs until you approve it, by typing yes or with --approve "
        "DIGEST. Nothing calls this on a schedule. To plan a rematch every night, run "
        "`python -m lastfix defend` from your own scheduler while the server is stopped, read the "
        "plan in the morning and approve its digest. Planning may cost what LASTFIX_PLANNING_USD "
        "allows.",
    )
    bout.add_argument(
        "--challenge",
        metavar="ID",
        help="use this waiting challenge. Without it the planning model proposes the new fix",
    )

    title = commands.add_parser(
        "publish-title", parents=[shared], help="publish who holds the title and what broke"
    )
    title.add_argument("--allow-rehearsal", action="store_true")
    title.add_argument("--yes", action="store_true", help="really publish it")

    for name, text in (
        ("export-demo", "publish the sanitised report of a finished experiment"),
        ("import-demo", "show a report that was exported elsewhere"),
    ):
        command = commands.add_parser(name, parents=[shared], help=text)
        command.add_argument("--allow-rehearsal", action="store_true")
        if name == "export-demo":
            command.add_argument("experiment_id")
            command.add_argument("--yes", action="store_true", help="really publish it")
        else:
            command.add_argument("file", type=Path)

    again = commands.add_parser("replay", parents=[shared], help="how to measure the patches again")
    again.add_argument("experiment_id")
    return parser


if __name__ == "__main__":
    sys.exit(main())
