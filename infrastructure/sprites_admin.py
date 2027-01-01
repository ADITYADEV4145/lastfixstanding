"""Sets up, shows and removes this product's own Sprites and grants, and runs commands on the hub.

    uv run python infrastructure/sprites_admin.py setup --model openrouter-free
    uv run python infrastructure/sprites_admin.py on-hub doctor --live
    uv run python infrastructure/sprites_admin.py publish EXPERIMENT_ID
    uv run python infrastructure/sprites_admin.py status
    uv run python infrastructure/sprites_admin.py teardown [--keep-hub]

setup, publish and teardown only print their plan until --yes is added. Everything can be run
again, and setup skips what is done. With the fly program signed in and FLY_ORG set, tokens are
made as they are needed. Without it, SPRITES_TOKEN and LASTFIX_HUB_TOKEN have to be set. No token
is ever printed.
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import hashlib
import io
import os
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lastfix.compose import passphrase
from lastfix.contracts.interfaces import LifecycleError, SandboxNotFound
from lastfix.lifecycle import SpritesApi, SpritesApiConfig, run_policy
from lastfix.lifecycle.names import HUB, PREFIX, SHORT
from lastfix.lifecycle.network import (
    AUTHORISER_PORT,
    AUTHORISER_SERVICE,
    BUILD_POLICY,
    MAX_LANES,
    app_service,
    raw_service,
)
from lastfix.lifecycle.sprites import ANY_SPRITE, CONTROLLER_LABEL
from lastfix.lifecycle.template import UV_VERSION
from lastfix.settings import Settings, SettingsError

GRANT_PREFIX = "lastfix-"
HOME = "/home/sprite"
APP = f"{HOME}/lastfix"
CONFIG = f"{HOME}/.config/lastfix"
TOKEN_FILE = f"{CONFIG}/sprites-token"
SETTINGS_FILE = f"{CONFIG}/hub.env"
REPO = Path(__file__).resolve().parents[1]
WEB = REPO / "apps" / "web"
MODELS = Path(__file__).resolve().parent / "models"
PHRASE = "LASTFIX_OWNER_PASSPHRASE_SHA256"
MAX_UPLOAD = 16 * 1024 * 1024
LOAD = f'set -a; . "{SETTINGS_FILE}"; set +a; '
EXPORT = f"{CONFIG}/export-next"
# The database belongs to one process, so a report can only be exported while the server is down.
SERVER_NOTE = f"{CONFIG}/server.pid"
SERVER_MARK = "SERVED_BY=lastfix-hub"
SERVE = (
    LOAD
    + f'export {SERVER_MARK}; echo "$$" >"{SERVER_NOTE}"; '
    + f'next="{EXPORT}"; if [ -s "$next" ]; then .venv/bin/python -m lastfix export-demo '
    + '"$(cat "$next")" --yes >"$next.log" 2>&1; echo "$?" >"$next.exit"; rm -f "$next"; fi; '
    + "exec .venv/bin/python -m lastfix serve"
)
# The number alone could belong to something else by now, so the mark has to be there as well.
END_SERVER = [
    "sh",
    "-c",
    'pid=$(cat "$1") && tr "\\0" "\\n" <"/proc/$pid/environ" | grep -qxF -- "$2" '
    '&& kill -TERM "$pid"',
    "sh",
    SERVER_NOTE,
    SERVER_MARK,
]
Fly = Callable[[Sequence[str]], str]
# What the two kinds of token for the hub mean, in the plan.
HUB_TOKENS = {
    "org": "which covers EVERY Sprite of this organization for 7 days and 120 creates",
    "prefix": "which covers names that begin with lfx- only",
}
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
                ANY_SPRITE,
                "The evaluator sends its workload to the patched application",
            )
            for lane in range(MAX_LANES)
        ),
        grant(
            "authoriser",
            AUTHORISER_SERVICE,
            ANY_SPRITE,
            CONTROLLER_LABEL,
            "The application asks the evaluator's stand-in authoriser",
        ),
    ]
    if with_lifecycle:
        why = "The controller manages experiment sandboxes without a stored token"
        wanted += [grant(op, f"sprite.{op}", CONTROLLER_LABEL, ANY_SPRITE, why) for op in LIFECYCLE]
    return wanted


async def ours(api: SpritesApi) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The hub by name and label, sandboxes by names only we give, and grants by our prefix."""
    starts = tuple(f"{PREFIX}{short}-" for short in SHORT.values())
    sprites = [
        s
        for s in [*await api.list_sprites(PREFIX), *await api.list_sprites(HUB)]
        if s["name"].startswith(starts)
        or (s["name"] == HUB and CONTROLLER_LABEL in (s.get("labels") or []))
    ]
    return sprites, [g for g in await api.list_grants() if g["id"].startswith(GRANT_PREFIX)]


async def status(api: SpritesApi) -> None:
    sprites, held = await ours(api)
    total = len(await api.list_sprites(""))
    print(f"{total} Sprites in the organization, {len(sprites)} are Last Fix Standing's")
    for s in sprites:
        print(f"  {s['name']}  {s.get('status')}  {' '.join(s.get('labels') or [])}")
    for g in held:
        source, target = (g[k]["labels_all"] for k in ("source", "target"))
        print(f"  grant {g['id']}: {source} may use {g['service_name']} on {target}")


@dataclass(frozen=True, slots=True)
class Plan:
    """What one setup does. Values that are secret stay out of its repr."""

    org: str | None
    chosen: Mapping[str, str] = field(repr=False)
    hub_token: str | None = field(default=None, repr=False)
    token_kind: str | None = None
    spend_usd: int = 1
    lifecycle: bool = False
    new_phrase: bool = False
    web: bool = True


def progress(text: str) -> None:
    print(text, file=sys.stderr, flush=True)


def explain(plan: Plan, commit: str) -> None:
    wanted = grants(plan.lifecycle)
    shown = [f"   {k}={v}" for k, v in sorted(plan.chosen.items()) if k != PHRASE]
    print(f"1. Create the Sprite {HUB} with label {CONTROLLER_LABEL}, 2 CPUs and 2 GB at most")
    print(f"2. Copy commit {commit[:12]} to it and install the locked packages")
    print("3. " + (f"Copy the web pages, {web_state()}" if plan.web else "Copy no web pages"))
    chosen = "the one in LASTFIX_HUB_TOKEN"
    print(f"4. Store its token, {HUB_TOKENS.get(plan.token_kind or '', chosen)}")
    print("5. Ask you for a passphrase if there is none yet, and store its hash with")
    print("\n".join(shown or ["   the settings that are there already"]))
    print(f"6. Serve the pages on port 8080 and offer the authoriser on port {AUTHORISER_PORT}")
    print(f"7. Limit what it may cost to {plan.spend_usd} dollars a month")
    print(f"8. Make {len(wanted)} grants:")
    for g in wanted:
        source, target = (g[k]["labels_all"][0] for k in ("source", "target"))
        print(f"   {g['id']}: {source} may use {g['service_name']} on {target}")
    print("The page stays private to your Fly.io organization.")
    print("Each template gets these network rules from the controller, first while it installs")
    print(f"  {[dict(r) for r in BUILD_POLICY]}\nand then before its checkpoint")
    print(f"  {run_policy(['<the model gateway, only for claude-code and codex>'])}")


async def setup(
    api: SpritesApi | None,
    plan: Plan,
    *,
    yes: bool,
    fly: Fly | None = None,
    ask: Callable[[], str] | None = None,
) -> None:
    commit = _git("rev-parse", "HEAD").decode().strip()
    explain(plan, commit)
    if _git("status", "--porcelain").strip():
        progress("Note: only committed work is copied, and this checkout has uncommitted changes.")
    check_settings({PHRASE: "0" * 64, **plan.chosen})
    if not yes or api is None:
        print("Nothing was changed. Add --yes to do this. It uses Fly.io credit.")
        return
    busy = [str(s["name"]) for s in await api.list_sprites(PREFIX)]
    if busy:
        raise SystemExit(
            f"These sandboxes exist, so an experiment may be running: {', '.join(busy)}. Wait for "
            "its end, or remove leftovers with teardown --keep-hub --yes"
        )
    progress("1/8 the hub")
    await _hub(api)
    progress("2/8 the code and its packages, a few minutes the first time")
    await _install(api, commit)
    progress("3/8 the web pages")
    if plan.web:
        await _pages(api)
    progress("4/8 the token")
    await _token(api, plan)
    progress("5/8 the settings")
    release = await _settings(api, plan, commit, ask or _ask_phrase)
    progress("6/8 the services")
    await _services(api, release)
    progress("7/8 the spending limit")
    _limit(plan, fly)
    progress("8/8 the grants")
    await _grants(api, grants(plan.lifecycle))
    await _answers(api)
    address = (await api.get_sprite(HUB)).get("url")
    print(f"\nDone. The hub serves commit {commit[:12]}.")
    if address:
        print(f"Its page, for people signed in to your Fly.io organization: {address}")
    print("Next, connect the services in the Fly.io dashboard as docs/LIVE_RUN.md says, then run")
    print("  uv run python infrastructure/sprites_admin.py on-hub doctor --live")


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
        print("There is nothing of Last Fix Standing's to delete.")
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
    mark = f"{APP}/.venv/lastfix-commit"
    if await _reads(api, mark) == commit:
        progress("    already there")
        return
    with tempfile.TemporaryDirectory(prefix="lastfix-setup-") as scratch:
        bundle = Path(scratch, "lastfix.bundle")
        _git("bundle", "create", "-q", str(bundle), "HEAD")
        data = await asyncio.to_thread(bundle.read_bytes)
    await _send(api, "/tmp/lastfix.bundle", data, "the repository")  # noqa: S108
    tools = f"{HOME}/.tools"
    steps: list[list[str]] = [
        ["sh", "-c", '[ -d "$1/.git" ] || git init -q "$1"', "sh", APP],
        ["git", "-C", APP, "fetch", "-q", "/tmp/lastfix.bundle", "HEAD"],  # noqa: S108
        ["git", "-C", APP, "checkout", "-q", "--force", "--detach", commit],
        ["python3", "-m", "venv", tools],
        [f"{tools}/bin/python", "-m", "pip", "install", "-q", f"uv=={UV_VERSION}"],
        [f"{tools}/bin/uv", "sync", "-q", "--frozen", "--no-dev", "--project", APP],
        ["sh", "-c", 'printf %s "$1" >"$2"', "sh", commit, mark],
    ]
    for argv in steps:
        progress(
            f"    {' '.join(Path(argv[0]).name if i == 0 else a for i, a in enumerate(argv[:2]))}"
        )
        await _run(api, argv)


def web_state() -> str:
    if (WEB / "out" / "index.html").is_file():
        return "as they were built in apps/web/out"
    if shutil.which("npm"):
        return "which are built first"
    return "which are NOT BUILT, and npm is missing here"


def pack_pages(folder: Path) -> bytes:
    """The same bytes for the same pages, so that an unchanged build is not sent again."""
    packed = io.BytesIO()
    with tarfile.open(fileobj=packed, mode="w") as tar:
        for path in sorted(folder.rglob("*")):
            if path.is_file() and not path.is_symlink():
                entry = tarfile.TarInfo(path.relative_to(folder).as_posix())
                entry.size, entry.mode = path.stat().st_size, 0o644
                with path.open("rb") as source:
                    tar.addfile(entry, source)
    return packed.getvalue()


async def _pages(api: SpritesApi) -> None:
    if not (WEB / "out" / "index.html").is_file():
        npm = shutil.which("npm")
        if npm is None:
            raise SystemExit(
                "The web pages are not built and npm is not installed. Install Node 22, or build "
                "apps/web elsewhere and copy its folder `out` here. --no-web leaves them out"
            )
        for step in (["ci"], ["run", "build"]):
            progress(f"    npm {' '.join(step)}")
            done = await asyncio.to_thread(
                subprocess.run, [npm, *step], cwd=WEB, stdout=sys.stderr, check=False
            )
            if done.returncode != 0:
                raise SystemExit(f"npm {' '.join(step)} failed in {WEB}. Its output is above")
    data = await asyncio.to_thread(pack_pages, WEB / "out")
    digest = hashlib.sha256(data).hexdigest()
    target = f"{APP}/apps/web/out"
    if await _reads(api, f"{target}.sha256") == digest:
        progress("    already there")
        return
    await _send(api, "/tmp/lastfix-pages.tar", data, "the web pages")  # noqa: S108
    unpack = (
        'rm -rf -- "$2.new" && mkdir -p "$2.new" && tar -xf "$1" --no-same-owner -C "$2.new" && '
        'rm -rf -- "$2" && mv -- "$2.new" "$2" && printf %s "$3" >"$2.sha256"'
    )
    await _run(api, ["sh", "-c", unpack, "sh", "/tmp/lastfix-pages.tar", target, digest])  # noqa: S108


async def _token(api: SpritesApi, plan: Plan) -> None:
    if plan.hub_token is None:
        done = await api.exec(HUB, ["test", "-s", TOKEN_FILE], timeout_s=30)
        if done.exit_code != 0:
            raise SystemExit(
                "The hub has no token yet. Sign in with `fly auth login` and give --org, or set "
                "LASTFIX_HUB_TOKEN as docs/SPRITES_RUNBOOK.md shows"
            )
        progress("    keeping the one that is there")
        return
    await _secret(api, TOKEN_FILE, plan.hub_token)


async def _settings(api: SpritesApi, plan: Plan, commit: str, ask: Callable[[], str]) -> str:
    """Earlier settings stay unless this setup changes them. Returns a mark for this release."""
    known = parse_settings(await _reads(api, SETTINGS_FILE) or "")
    if plan.chosen.get("LASTFIX_CODING_AGENT"):
        # Another model's limits and prices must not survive a change of model.
        gone = {n for path in MODELS.glob("*.env") for n in parse_settings(path.read_text())}
        known = {k: v for k, v in known.items() if k not in gone}
    values = {**known, **plan.chosen}
    values["LASTFIX_MODE"] = "sprites"
    values["LASTFIX_SPRITES_TOKEN_FILE"] = TOKEN_FILE
    values.setdefault("LASTFIX_MAX_SANDBOXES", "2")
    values.setdefault("LASTFIX_DATA_DIR", f"{HOME}/lastfix-data")
    if plan.new_phrase or not values.get(PHRASE):
        values[PHRASE] = passphrase.digest(ask())
    check_settings(values)
    text = "".join(f"{k}={shlex.quote(v)}\n" for k, v in sorted(values.items()) if v)
    await _secret(api, SETTINGS_FILE, text)
    return f"{commit[:12]}-{hashlib.sha256(text.encode()).hexdigest()[:12]}"


async def _services(api: SpritesApi, release: str) -> None:
    await api.put_service(HUB, AUTHORISER_SERVICE, raw_service(AUTHORISER_PORT))
    await api.put_service(
        HUB,
        "http",
        {
            "endpoint": {"port": 8080, "protocol": "http"},
            # The last argument is unused. It makes a new release a new definition.
            "process": {"argv": ["sh", "-c", SERVE, "lastfix", release], "cwd": APP},
            "restart": "always",
        },
    )
    # Fly.io's pages do not say whether a new definition restarts the process. Ending it does.
    await api.exec(HUB, END_SERVER, timeout_s=30)


def _limit(plan: Plan, fly: Fly | None) -> None:
    command = ["sprites", "spend-limit", "set", HUB, str(plan.spend_usd)]
    command += ["-o", plan.org] if plan.org else []
    if fly is None:
        progress(f"    not set, because fly is not here. Run: fly {shlex.join(command)}")
        return
    try:
        fly(command)
    except FlyError as error:
        progress(f"    not set: {error}. Set it on the Sprite's page in the dashboard")


async def _grants(api: SpritesApi, wanted: Sequence[dict[str, Any]]) -> None:
    held = {(g["service_name"], g["id"]): g for g in await api.list_grants()}
    for g in wanted:
        old = held.get((g["service_name"], g["id"]))
        if old and all(old.get(k) == g[k] for k in ("source", "target")):
            continue
        if old:
            await api.delete_grant(g["service_name"], g["id"])
        await api.create_grant(g)


async def _answers(api: SpritesApi) -> None:
    """The server is only believed once it answers. Fly.io restarts it after about a minute."""
    ask = (
        "import sys, time, urllib.request\n"
        "for _ in range(240):\n"
        "    try:\n"
        "        urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=2)\n"
        "        sys.exit(0)\n"
        "    except OSError:\n"
        "        time.sleep(0.5)\n"
        "sys.exit(1)\n"
    )
    done = await api.exec(HUB, ["python3", "-c", ask], timeout_s=180)
    if done.exit_code != 0:
        raise SystemExit(
            f"The server on {HUB} does not answer on port 8080. See why with: "
            "uv run python infrastructure/sprites_admin.py on-hub doctor"
        )


async def _secret(api: SpritesApi, path: str, text: str) -> None:
    """Uses the file call, because command arguments show up in the Sprite's session list."""
    await _run(api, ["mkdir", "-p", "-m", "700", CONFIG])
    await api.write_file(HUB, path, text.encode(), mode="0600")
    await _run(api, ["chown", "sprite:", path], user="root")


async def _send(api: SpritesApi, path: str, data: bytes, what: str) -> None:
    """One upload may hold 16 MiB, so a longer file goes in parts that are joined there."""
    if len(data) <= MAX_UPLOAD:
        await api.write_file(HUB, path, data)
        return
    parts = [data[at : at + MAX_UPLOAD] for at in range(0, len(data), MAX_UPLOAD)]
    names = [f"{path}.part{number:03}" for number in range(len(parts))]
    for number, (name, part) in enumerate(zip(names, parts, strict=True), 1):
        progress(f"    {what}, part {number} of {len(parts)}")
        await api.write_file(HUB, name, part)
    # Files that arrive this way belong to root, and so does one left from an earlier setup.
    join = 'to=$1; shift; cat -- "$@" >"$to" && rm -f -- "$@"'
    await _run(api, ["sh", "-c", join, "sh", path, *names], user="root")


async def _reads(api: SpritesApi, path: str) -> str | None:
    done = await api.exec(HUB, ["cat", "--", path], timeout_s=30)
    return done.stdout.decode().strip() if done.exit_code == 0 else None


async def _run(api: SpritesApi, argv: Sequence[str], user: str | None = None) -> None:
    done = await api.exec(HUB, argv, user=user, timeout_s=580)
    if done.exit_code != 0 or done.timed_out:
        detail = done.stderr.decode(errors="replace").strip()[-400:]
        why = "took too long" if done.timed_out else f"ended with exit code {done.exit_code}"
        raise SystemExit(
            f"`{' '.join(argv[:3])[:120]}` on {HUB} {why}: {detail}\n"
            "Setup can be run again. It goes on from here"
        )


_START = """
log=$1; shift
: >"$log"
setsid sh -c 'log=$1; shift; echo $$ >"$log.pid"; "$@" >"$log" 2>&1; echo $? >"$log.exit"' \
  sh "$log" "$@" </dev/null >/dev/null 2>&1 &
"""
_FOLLOW = 'tail -c "+$2" -- "$1" || exit 98; [ -s "$1.exit" ] || exit 99; exit "$(cat "$1.exit")"'
# A shell's background work ignores an interrupt, so this is the signal the commands listen to.
_STOP = 'kill -TERM "-$(cat "$1.pid")"'
RUNNING, LOST = 99, 98


async def on_hub(api: SpritesApi, args: Sequence[str], *, poll_s: float = 3) -> int:
    """Runs `python -m lastfix ARGS` on the hub, however long it takes, and shows its output."""
    first = args[0] if args else ""
    module = {
        "calibrate": "lastfix.compose.calibrate",
        "rejudge": "lastfix.compose.rejudge",
    }.get(first, f"lastfix.{first}" if first.startswith("connectors.") else "lastfix")
    rest = args[1:] if module != "lastfix" else args
    log = f"/tmp/lastfix-{hashlib.sha256(os.urandom(16)).hexdigest()[:12]}.log"  # noqa: S108
    script = LOAD + 'exec .venv/bin/python -m "$@"'
    command = ["sh", "-c", script, "sh", module, *rest]
    start = await api.exec(HUB, ["sh", "-c", _START, "sh", log, *command], cwd=APP, timeout_s=30)
    if start.exit_code != 0:
        raise SystemExit(f"the command could not be started on {HUB}")
    seen = 0
    try:
        while True:
            await asyncio.sleep(poll_s)
            done = await api.exec(
                HUB, ["sh", "-c", _FOLLOW, "sh", log, str(seen + 1)], timeout_s=30
            )
            seen += len(done.stdout)
            print(done.stdout.decode(errors="replace"), end="", flush=True)
            if done.exit_code == LOST:
                raise SystemExit(
                    f"The command on {HUB} left no log, so Fly.io probably ended it. Open a shell "
                    f"instead: fly sprites exec -s {HUB}"
                )
            if done.exit_code != RUNNING and not done.truncated:
                return done.exit_code
    except (asyncio.CancelledError, KeyboardInterrupt):
        progress("Stopping it. It removes what it made first.")
        await api.exec(HUB, ["sh", "-c", _STOP, "sh", log], timeout_s=30)
        raise


async def publish(api: SpritesApi, experiment_id: str, *, yes: bool, wait_s: float = 90) -> None:
    """The sanitised report of one finished experiment, on the hub's own page."""
    if re.fullmatch(r"[A-Za-z0-9_-]{1,80}", experiment_id) is None:
        raise SystemExit("that is not the id of an experiment")
    print(f"Restarts the server on {HUB} and exports the public report of {experiment_id}.")
    print("The page is still private then. Opening it to everyone is a separate step:")
    print(f"  fly sprites config update {HUB} --url-auth public")
    if not yes:
        print("Nothing was changed. Add --yes to do this.")
        return
    if busy := [str(s["name"]) for s in await api.list_sprites(PREFIX)]:
        raise SystemExit(f"An experiment may be running: {', '.join(busy)}")
    ask = 'rm -f -- "$1.exit" "$1.log"; printf %s "$2" >"$1"'
    await _run(api, ["sh", "-c", ask, "sh", EXPORT, experiment_id])
    await api.exec(HUB, END_SERVER, timeout_s=30)
    deadline = asyncio.get_running_loop().time() + wait_s
    while (code := await _reads(api, f"{EXPORT}.exit")) is None:
        if asyncio.get_running_loop().time() > deadline:
            raise SystemExit(f"The server on {HUB} did not start again. Run setup again")
        await asyncio.sleep(1)
    print(await _reads(api, f"{EXPORT}.log"))
    await _answers(api)
    if code != "0":
        raise SystemExit("Nothing was exported. The reason is above")


class FlyError(Exception):
    pass


def fly_program() -> Fly | None:
    path = shutil.which("fly") or shutil.which("flyctl")
    if path is None:
        return None

    def run(args: Sequence[str]) -> str:
        done = subprocess.run(  # noqa: S603
            [path, *args], capture_output=True, text=True, timeout=60, check=False
        )
        if done.returncode != 0:
            said = done.stderr.strip()[-300:]
            clock = (
                ". If you are signed in, check that this computer's clock is right"
                if "401" in said or "unauthorized" in said.lower()
                else ""
            )
            raise FlyError(f"`fly {' '.join(args[:3])}` failed: {said}{clock}")
        return done.stdout.strip()

    return run


def make_tokens(fly: Fly, org: str, *, hub: str | None) -> tuple[str, str | None]:
    """Two short-lived tokens. They go from fly into memory and are never shown."""
    create = ["tokens", "create", "sprites", "--org", org, "--name"]
    mine = fly([*create, "lastfix-setup", "--expiry", "2h"])
    if hub is None:
        return mine, None
    limits = ["--max-sprites", "120", "--expiry", "168h"]
    if hub == "prefix":
        limits = ["--name-prefix", PREFIX, *limits]
    return mine, fly([*create, "lastfix-hub", *limits])


def parse_settings(text: str) -> dict[str, str]:
    """Lines of NAME=value with the quotes a shell would take. Anything else is refused."""
    found = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, mark, value = line.partition("=")
        if not mark or not name.startswith("LASTFIX_") or not name.isidentifier():
            raise SystemExit(f"this line is not a LASTFIX_ setting: {name[:40]}")
        found[name] = " ".join(shlex.split(value))
    return {k: v for k, v in found.items() if v}


def chosen_settings(model: str | None, file: Path | None, repo: str | None) -> dict[str, str]:
    values: dict[str, str] = {}
    if model:
        values |= parse_settings((MODELS / f"{model}.env").read_text())
    if file:
        values |= parse_settings(file.read_text())
    if repo:
        values["LASTFIX_GITHUB_REPO"] = repo
    if "LASTFIX_SPRITES_TOKEN" in values:
        raise SystemExit("Leave LASTFIX_SPRITES_TOKEN out. Setup stores the token on its own")
    return values


def check_settings(values: Mapping[str, str]) -> None:
    try:
        Settings.from_env({**values, "LASTFIX_MODE": "sprites"})
    except SettingsError as error:
        raise SystemExit("These settings are not right:\n" + "\n".join(error.problems)) from error


def _ask_phrase() -> str:
    if not sys.stdin.isatty():
        raise SystemExit(
            f"Nobody can type a passphrase here. Make one with `python -m lastfix "
            f"hash-passphrase` and set {PHRASE}"
        )
    first = getpass.getpass(
        "Passphrase for the owner of this Last Fix Standing, 12 characters or more: "
    )
    if getpass.getpass("Once more: ") != first:
        raise SystemExit("The two passphrases differ")
    return first


def _git(*args: str) -> bytes:
    argv = ["git", "-C", str(REPO), *args]
    return subprocess.run(argv, check=True, capture_output=True, timeout=60).stdout  # noqa: S603


async def _main(args: argparse.Namespace) -> int:
    fly = fly_program()
    token, hub_token = os.environ.get("SPRITES_TOKEN"), os.environ.get("LASTFIX_HUB_TOKEN")
    acting = args.command != "setup" or args.yes
    if token is None and acting:
        if fly is None or not args.org:
            raise SystemExit(
                "Set FLY_ORG or give --org, and sign in with `fly auth login`, so that short-lived "
                "tokens can be made. Or set SPRITES_TOKEN"
            )
        wants_hub = args.command == "setup" and hub_token is None
        token, made = make_tokens(fly, args.org, hub=args.hub_token if wants_hub else None)
        hub_token = hub_token or made
    api = SpritesApi(SpritesApiConfig(token=token, stream_timeout_s=420)) if token else None
    try:
        if args.command == "setup":
            chosen = chosen_settings(args.model, args.settings, args.repo)
            if os.environ.get(PHRASE):
                chosen[PHRASE] = os.environ[PHRASE]
            plan = Plan(
                org=args.org,
                chosen=chosen,
                hub_token=hub_token,
                token_kind=None if os.environ.get("LASTFIX_HUB_TOKEN") else args.hub_token,
                spend_usd=args.spend,
                lifecycle=args.lifecycle_grants,
                new_phrase=args.new_passphrase,
                web=not args.no_web,
            )
            await setup(api, plan, yes=args.yes, fly=fly)
            return 0
        assert api is not None  # noqa: S101
        if args.command == "status":
            await status(api)
        elif args.command == "publish":
            await publish(api, args.experiment_id, yes=args.yes)
        elif args.command == "on-hub":
            return await on_hub(api, args.arguments)
        else:
            await teardown(api, yes=args.yes, keep_hub=args.keep_hub)
        return 0
    finally:
        if api is not None:
            await api.close()


def parser() -> argparse.ArgumentParser:
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument(
        "-o", "--org", default=os.environ.get("FLY_ORG"), help="the Fly.io organization, or FLY_ORG"
    )
    top = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = top.add_subparsers(dest="command", required=True)
    commands.add_parser("status", parents=[shared])
    make = commands.add_parser("setup", parents=[shared])
    make.add_argument("--model", choices=sorted(p.stem for p in MODELS.glob("*.env")))
    make.add_argument("--settings", type=Path, help="a file with more LASTFIX_ settings")
    make.add_argument("--repo", metavar="OWNER/NAME", help="the repository issues come from")
    make.add_argument(
        "--hub-token",
        choices=sorted(HUB_TOKENS),
        default="prefix",
        help="what the hub may reach. Only claude-code and codex-plan need org",
    )
    make.add_argument("--spend", type=int, default=1, help="dollars a month for the hub")
    make.add_argument("--new-passphrase", action="store_true")
    make.add_argument("--no-web", action="store_true", help="leave the pages out")
    make.add_argument("--lifecycle-grants", action="store_true", help="see the runbook first")
    there = commands.add_parser("on-hub", parents=[shared], help="run python -m lastfix there")
    there.add_argument("arguments", nargs=argparse.REMAINDER, metavar="COMMAND")
    show = commands.add_parser("publish", parents=[shared], help="export one finished experiment")
    show.add_argument("experiment_id")
    remove = commands.add_parser("teardown", parents=[shared])
    remove.add_argument("--keep-hub", action="store_true", help="only remove leftover sandboxes")
    for command in (make, show, remove):
        command.add_argument("--yes", action="store_true", help="really do it")
    return top


def main() -> None:
    try:
        raise SystemExit(asyncio.run(_main(parser().parse_args())))
    except (LifecycleError, FlyError) as error:
        raise SystemExit(f"Stopped: {error}") from error
    except KeyboardInterrupt:
        raise SystemExit(130) from None


if __name__ == "__main__":
    main()
