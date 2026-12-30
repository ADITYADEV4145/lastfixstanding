"""Looks at what a mode needs. It reads this machine only and never contacts a service.

`live.py` is the other half, which tries the real services.
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast

from ..evaluation import HarnessAssets, parse_patch
from ..rehearsal import Fixes
from ..settings import REPO_ROOT, Mode, Settings
from ..workers.adapters import ADAPTERS, AdapterName
from ..workers.loop import ADAPTER, contract_knows_the_loop
from .minds import SetupError, model_hosts
from .parts import head_commit

State = Literal["ok", "missing", "not tested"]


@dataclass(frozen=True, slots=True)
class Check:
    state: State
    what: str
    detail: str
    needed: bool = True


def examine(settings: Settings, env: Mapping[str, str] = os.environ) -> list[Check]:
    checks = [*_machine(settings), *_source(), _data(settings), *_server(settings)]
    if settings.mode is Mode.REHEARSAL:
        checks += _rehearsal(settings)
    else:
        checks += _model(settings, env)
    if settings.mode is Mode.LOCAL:
        checks.append(
            Check(
                "not tested",
                "isolation",
                "there is none in local mode, so run only code you trust",
                False,
            )
        )
    if settings.mode is Mode.SPRITES:
        checks += _sprites(settings, env)
    return checks


def ready(checks: list[Check]) -> bool:
    return not any(c.state == "missing" and c.needed for c in checks)


def describe(settings: Settings, checks: list[Check]) -> str:
    lines = [f"Mode: {settings.mode.value}", ""]
    for check in checks:
        extra = "" if check.needed or check.state != "missing" else " (optional)"
        lines.append(f"{check.state:<11} {check.what}: {check.detail}{extra}")
    lines.append("")
    if ready(checks):
        lines.append("Nothing needed is missing. What says 'not tested' was not tried.")
    else:
        lines.append("Something needed is missing.")
    lines.append("No service was contacted.")
    return "\n".join(lines)


def _machine(settings: Settings) -> list[Check]:
    version = ".".join(map(str, sys.version_info[:3]))
    good = (3, 12) <= sys.version_info[:2] < (3, 14)
    checks = [Check("ok" if good else "missing", "Python 3.12 or 3.13", f"this is {version}")]
    # On Sprites the shop is installed inside its sandbox, with a uv of its own.
    for name in ("git",) if settings.mode is Mode.SPRITES else ("git", "uv"):
        found = shutil.which(name)
        checks.append(Check("ok" if found else "missing", name, found or "not on the PATH"))
    checks.append(
        Check("not tested", "PyPI", "the first run downloads the shop's locked packages from it")
    )
    return checks


def _source() -> list[Check]:
    try:
        commit = Check("ok", "source commit", head_commit()[:12])
    except SetupError as exc:
        commit = Check("missing", "source commit", str(exc))
    try:
        assets = HarnessAssets()
        assets.fixture()
        assets.heldout()
        shop = (REPO_ROOT / "demo" / "lastdrop" / "app").is_dir()
        evaluator = Check(
            "ok" if shop and assets.authoriser_script.is_file() else "missing",
            "shop and evaluator",
            "in this checkout",
        )
    except (OSError, ValueError, KeyError):
        evaluator = Check("missing", "shop and evaluator", "files of the checkout are damaged")
    return [commit, evaluator]


def _data(settings: Settings) -> Check:
    """Asks for write access in the nearest folder that exists, and leaves nothing behind."""
    folder = settings.data_dir
    while not folder.exists():
        folder = folder.parent
    try:
        with tempfile.TemporaryFile(dir=folder):
            return Check("ok", "data folder", f"{settings.data_dir}{_warning(settings)}")
    except OSError:
        return Check("missing", "data folder", f"{folder} is not writable")


def _warning(settings: Settings) -> str:
    inside = settings.data_dir.resolve().is_relative_to(REPO_ROOT)
    if settings.mode is Mode.LOCAL and inside:
        return ", inside the checkout, so an agent works a few folders away from the hidden cases"
    return ""


def _server(settings: Settings) -> list[Check]:
    pages = (settings.web_dir / "index.html").is_file()
    phrase = settings.passphrase_sha256 is not None
    return [
        Check(
            "ok" if pages else "missing",
            "web pages",
            str(settings.web_dir) if pages else "not built, only the API will answer",
            False,
        ),
        Check(
            "ok" if phrase else "missing",
            "owner passphrase",
            "a hash is set" if phrase else "FORKCAST_OWNER_PASSPHRASE_SHA256, needed to sign in",
            False,
        ),
    ]


def _rehearsal(settings: Settings) -> list[Check]:
    try:
        fixes = Fixes(settings.rehearsal_set)
        for draft in fixes.drafts:
            parse_patch(fixes.patch(draft.title) or b"")
    except Exception:
        return [Check("missing", "rehearsal patches", "the rehearsal folder is damaged")]
    count = len(fixes.drafts)
    return [
        Check(
            "ok", "rehearsal patches", f"{count} prepared in advance, set {settings.rehearsal_set}"
        ),
        Check("ok", "model", "none is used in a rehearsal"),
    ]


def _model(settings: Settings, env: Mapping[str, str]) -> list[Check]:
    if settings.coding_agent == "none":
        checks = [Check("missing", "coding agent", "FORKCAST_CODING_AGENT is not set")]
    elif settings.coding_agent == ADAPTER:
        known = contract_knows_the_loop()
        checks = [
            Check(
                "ok" if known else "missing",
                "coding agent",
                f"built in, {settings.loop_requests} requests for each fix"
                if known
                else f"AgentRun.adapter in contracts/models.py does not list {ADAPTER} yet",
            )
        ]
    elif settings.mode is Mode.SPRITES:
        detail = f"{settings.coding_agent}, has to be installed in the Sprite's image"
        checks = [Check("not tested", "coding agent", detail)]
    else:
        name = ADAPTERS[cast(AdapterName, settings.coding_agent)].executable
        found = shutil.which(name)
        checks = [
            Check("ok" if found else "missing", "coding agent", found or f"no program {name}")
        ]
    if settings.coding_agent != "none":
        cost = "costs money" if settings.model_metered else "on the free list"
        named = f"{settings.model or "the program's own choice"}, {cost}"
        checks.append(Check("not tested", "model", named))
    checks += _planning(settings)
    if unset := [name for name in settings.agent_env if not env.get(name)]:
        checks.append(Check("missing", "agent variables", ", ".join(unset)))
    if settings.coding_agent != "none" and settings.model_metered and not settings.max_model_usd:
        checks.append(
            Check("missing", "model budget", "FORKCAST_MAX_MODEL_USD is 0, so no plan can pay")
        )
    return checks


def _planning(settings: Settings) -> list[Check]:
    """A plan is made before anyone approves anything, so its cost is allowed on its own."""
    if settings.planner == "none":
        return [Check("missing", "planner", "FORKCAST_PLANNER is not set")]
    where = "on this machine"
    if settings.mode is Mode.SPRITES and settings.planner == "cli":
        where = (
            "in a Sprite of its own that is made before any approval"
            if settings.planner_place == "sandbox"
            else "on the hub, through a second connection"
        )
    checks = [Check("not tested", "planner", f"{settings.planner}, {where}")]
    allowed = settings.planning_usd
    if allowed is None:
        detail = (
            "FORKCAST_PLANNING_USD is not set. Making a plan asks the model before you approve "
            "anything, so it stays off until you allow an amount. 0 is right for a free model"
        )
        checks.append(Check("missing", "planning budget", detail))
    elif settings.model_metered and allowed == 0:
        detail = "FORKCAST_PLANNING_USD is 0 and this model costs money, so no plan can be made"
        checks.append(Check("missing", "planning budget", detail))
    else:
        checks.append(Check("ok", "planning budget", f"up to ${allowed:g} before each approval"))
    return checks


def _sprites(settings: Settings, env: Mapping[str, str]) -> list[Check]:
    path = settings.sprites_token_file
    if env.get("FORKCAST_SPRITES_TOKEN"):
        token = Check("ok", "Sprites token", "set in the environment, a file is safer")
    elif path is None:
        token = Check("missing", "Sprites token", "FORKCAST_SPRITES_TOKEN_FILE is not set")
    elif not _holds_text(path):
        token = Check("missing", "Sprites token", "the file is missing, empty or not readable")
    elif path.stat().st_mode & 0o077:
        token = Check("missing", "Sprites token", "other users can read the file, use chmod 600")
    else:
        token = Check("ok", "Sprites token", "the file is readable, its contents were not checked")
    prefix = "fcx-cand-" if model_hosts(settings) else "forkcast-hub"
    return [
        token,
        Check("not tested", "Fly.io", "`doctor --live` tests it, and with --yes it uses credit"),
        Check("not tested", "connectors", f"the model's needs the name prefix {prefix}"),
    ]


def _holds_text(path: Path) -> bool:
    try:
        return bool(path.read_text().strip())
    except (OSError, UnicodeDecodeError):
        return False
