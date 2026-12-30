"""Sets up, shows and removes Forkcast's own Sprites and grants.

    export SPRITES_TOKEN=...      an organization token, only in the shell that runs this
    uv run python infrastructure/sprites_admin.py status
    uv run python infrastructure/sprites_admin.py setup --start "<command>" [--yes]
    uv run python infrastructure/sprites_admin.py teardown [--keep-hub] [--yes]

Without --yes, setup and teardown only print their plan. Everything can be run again.
FORKCAST_HUB_TOKEN, if set, is stored on the controller for its lifecycle calls.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import subprocess
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from forkcast.contracts.interfaces import SandboxNotFound
from forkcast.lifecycle import SpritesApi, SpritesApiConfig, run_policy
from forkcast.lifecycle.names import HUB, PREFIX, SHORT
from forkcast.lifecycle.network import (
    AUTHORISER_PORT,
    AUTHORISER_SERVICE,
    BUILD_POLICY,
    MAX_LANES,
    app_service,
)
from forkcast.lifecycle.sprites import CONTROLLER_LABEL, SANDBOX_LABEL
from forkcast.lifecycle.template import UV_VERSION

GRANT_PREFIX = "forkcast-"
HOME = "/home/sprite"
APP = f"{HOME}/forkcast"
TOKEN_FILE = f"{HOME}/.config/forkcast/sprites-token"
REPO = Path(__file__).resolve().parents[1]
LIFECYCLE = ("create", "start", "exec", "checkpoint", "fork", "stop", "destroy")


def grant(name: str, service: str, source: str, target: str, why: str) -> dict[str, Any]:
    return {
        "id": f"{GRANT_PREFIX}{name}",
        "service_name": service,
        "description": why,
        "source": {"labels_all": [source]},
        "target": {"labels_all": [target]},
    }


def grants(with_lifecycle: bool) -> list[dict[str, Any]]:
    wanted = [
        *(
            grant(
                "app" if lane == 0 else f"app-{lane + 1}",
                app_service(lane)[0],
                CONTROLLER_LABEL,
                SANDBOX_LABEL,
                "The evaluator sends its workload to the patched application",
            )
            for lane in range(MAX_LANES)
        ),
        grant(
            "authoriser",
            AUTHORISER_SERVICE,
            SANDBOX_LABEL,
            CONTROLLER_LABEL,
            "The application asks the evaluator's stand-in authoriser",
        ),
    ]
    if with_lifecycle:
        why = "The controller manages experiment sandboxes without a stored token"
        wanted += [
            grant(op, f"sprite.{op}", CONTROLLER_LABEL, SANDBOX_LABEL, why) for op in LIFECYCLE
        ]
    return wanted


async def ours(api: SpritesApi) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The hub and the sandboxes, each with our name and our label, and grants with our prefix."""
    starts = tuple(f"{PREFIX}{short}-" for short in SHORT.values())
    sprites = [
        s
        for s in [*await api.list_sprites(PREFIX), *await api.list_sprites(HUB)]
        if (s["name"].startswith(starts) and SANDBOX_LABEL in (s.get("labels") or []))
        or (s["name"] == HUB and CONTROLLER_LABEL in (s.get("labels") or []))
    ]
    return sprites, [g for g in await api.list_grants() if g["id"].startswith(GRANT_PREFIX)]


async def status(api: SpritesApi) -> None:
    sprites, held = await ours(api)
    total = len(await api.list_sprites(""))
    print(f"{total} Sprites in the organization, {len(sprites)} are Forkcast's")
    for s in sprites:
        print(f"  {s['name']}  {s.get('status')}  {' '.join(s.get('labels') or [])}")
    for g in held:
        source, target = (g[k]["labels_all"] for k in ("source", "target"))
        print(f"  grant {g['id']}: {source} may use {g['service_name']} on {target}")


async def setup(
    api: SpritesApi, *, yes: bool, start: str | None, hub_token: str | None, lifecycle: bool
) -> None:
    commit = _git("rev-parse", "HEAD").decode().strip()
    wanted = grants(lifecycle)
    print(f"1. Create the Sprite {HUB} with label {CONTROLLER_LABEL}, 2 CPUs and 2 GB at most")
    print(f"2. Copy commit {commit[:12]} to it and install the locked packages")
    print("3. " + ("Store the controller's token" if hub_token else "Store no token"))
    print(f"4. Offer the authoriser on port {AUTHORISER_PORT} to sandboxes only")
    print("5. " + (f"Serve the app: {start}" if start else "Start no app, --start was not given"))
    for i, g in enumerate(wanted, start=6):
        print(f"{i}. Grant {g['id']}: {g['source']} may use {g['service_name']} on {g['target']}")
    print("Each template gets these network rules from the controller, first while it installs")
    print(f"  {[dict(r) for r in BUILD_POLICY]}\nand then before its checkpoint")
    print(f"  {run_policy(['<model gateway host>'])}")
    if not yes:
        print("Nothing was changed. Add --yes to do this. It uses Fly.io credit.")
        return

    await _hub(api)
    await _install(api, commit)
    if hub_token:
        await _store_token(api, hub_token)
    endpoint = {"port": AUTHORISER_PORT, "protocol": "http"}
    await api.put_service(HUB, AUTHORISER_SERVICE, {"endpoint": endpoint})
    if start:
        env = {"FORKCAST_MODE": "sprites"}
        if hub_token:
            env["FORKCAST_SPRITES_TOKEN_FILE"] = TOKEN_FILE
        await api.put_service(
            HUB,
            "http",
            {
                "endpoint": {"port": 8080, "protocol": "http"},
                "process": {"argv": ["sh", "-c", start], "cwd": APP, "env": env},
                "restart": "always",
            },
        )
    held = {(g["service_name"], g["id"]): g for g in await api.list_grants()}
    for g in wanted:
        old = held.get((g["service_name"], g["id"]))
        if old and all(old.get(k) == g[k] for k in ("source", "target")):
            continue
        if old:
            await api.delete_grant(g["service_name"], g["id"])
        await api.create_grant(g)
    print("Done.")
    await status(api)


async def teardown(api: SpritesApi, *, yes: bool, keep_hub: bool) -> None:
    sprites, held = await ours(api)
    if keep_hub:
        sprites = [s for s in sprites if s["name"] != HUB]
        held = []
    # A checkpoint with live forks is pinned, so templates go after forks and the hub goes last.
    templates = f"{PREFIX}{SHORT['template']}-"
    sprites.sort(key=lambda s: (s["name"] == HUB, s["name"].startswith(templates), s["name"]))
    for s in sprites:
        print(f"delete Sprite {s['name']} ({s['id']})")
    for g in held:
        print(f"delete grant {g['id']} for {g['service_name']}")
    if not sprites and not held:
        print("There is nothing of Forkcast's to delete.")
    elif not yes:
        print("Nothing was changed. Add --yes to delete these for good.")
    else:
        for g in held:
            await api.delete_grant(g["service_name"], g["id"])
        for s in sprites:
            await api.delete_sprite(s["name"])
        print("Deleted.")


async def _hub(api: SpritesApi) -> None:
    try:
        found = await api.get_sprite(HUB)
    except SandboxNotFound:
        config = {"max_cpus": 2, "max_ram_gb": 2}
        await api.create_sprite({"name": HUB, "labels": [CONTROLLER_LABEL], "config": config})
        return
    if CONTROLLER_LABEL not in (found.get("labels") or []):
        raise SystemExit(f"a Sprite called {HUB} exists without our label, so it is left alone")


async def _install(api: SpritesApi, commit: str) -> None:
    with tempfile.TemporaryDirectory(prefix="forkcast-setup-") as scratch:
        bundle = Path(scratch, "forkcast.bundle")
        _git("bundle", "create", "-q", str(bundle), "HEAD")
        data = await asyncio.to_thread(bundle.read_bytes)
    if len(data) > 16 * 1024 * 1024:
        raise SystemExit("the repository is larger than the 16 MiB that one upload may hold")
    await api.write_file(HUB, "/tmp/forkcast.bundle", data)  # noqa: S108
    tools = f"{HOME}/.tools"
    steps: list[list[str]] = [
        ["sh", "-c", '[ -d "$1/.git" ] || git init -q "$1"', "sh", APP],
        ["git", "-C", APP, "fetch", "-q", "/tmp/forkcast.bundle", "HEAD"],  # noqa: S108
        ["git", "-C", APP, "checkout", "-q", "--detach", commit],
        ["python3", "-m", "venv", tools],
        [f"{tools}/bin/python", "-m", "pip", "install", "-q", f"uv=={UV_VERSION}"],
        [f"{tools}/bin/uv", "sync", "-q", "--frozen", "--no-dev", "--project", APP],
    ]
    for argv in steps:
        await _run(api, argv)


async def _store_token(api: SpritesApi, token: str) -> None:
    """Uses the file call, because command arguments show up in the Sprite's session list."""
    folder = TOKEN_FILE.rsplit("/", 1)[0]
    await _run(api, ["mkdir", "-p", "-m", "700", folder])
    await api.write_file(HUB, TOKEN_FILE, token.encode(), mode="0600")
    await _run(api, ["chown", "sprite:", TOKEN_FILE], user="root")


async def _run(api: SpritesApi, argv: Sequence[str], user: str | None = None) -> None:
    done = await api.exec(HUB, argv, user=user, timeout_s=400)
    if done.exit_code != 0 or done.timed_out:
        detail = done.stderr.decode(errors="replace").strip()[-400:]
        raise SystemExit(f"{argv[0]} failed on {HUB} (exit {done.exit_code}): {detail}")


def _git(*args: str) -> bytes:
    argv = ["git", "-C", str(REPO), *args]
    return subprocess.run(argv, check=True, capture_output=True, timeout=60).stdout  # noqa: S603


async def _main(args: argparse.Namespace) -> None:
    token = os.environ.get("SPRITES_TOKEN")
    if not token:
        raise SystemExit("SPRITES_TOKEN is not set")
    api = SpritesApi(SpritesApiConfig(token=token, stream_timeout_s=420))
    try:
        if args.command == "status":
            await status(api)
        elif args.command == "setup":
            await setup(
                api,
                yes=args.yes,
                start=args.start,
                hub_token=os.environ.get("FORKCAST_HUB_TOKEN"),
                lifecycle=args.lifecycle_grants,
            )
        else:
            await teardown(api, yes=args.yes, keep_hub=args.keep_hub)
    finally:
        await api.close()


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status")
    make = commands.add_parser("setup")
    make.add_argument("--start", help="command that serves the app on port 8080")
    make.add_argument("--lifecycle-grants", action="store_true", help="see the runbook first")
    remove = commands.add_parser("teardown")
    remove.add_argument("--keep-hub", action="store_true", help="only remove leftover sandboxes")
    for command in (make, remove):
        command.add_argument("--yes", action="store_true", help="really do it")
    asyncio.run(_main(parser.parse_args()))


if __name__ == "__main__":
    main()
