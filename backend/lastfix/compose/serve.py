from __future__ import annotations

import signal
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI

from ..api.app import create_app
from ..security.auth import InviteGate, OwnerAuth
from ..settings import Mode, Settings
from .parts import Composition, compose

# An open event stream would otherwise keep the server from stopping.
STREAM_GRACE_S = 3


def build_app(composition: Composition) -> FastAPI:
    settings = composition.settings

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            await composition.engine.start()
            yield
        finally:
            await composition.close()

    return create_app(
        composition.engine,
        OwnerAuth(settings.passphrase_sha256),
        invites=InviteGate(settings.invite_sha256),
        web_dir=settings.web_dir if settings.web_dir.is_dir() else None,
        secure_cookies=settings.secure_cookies,
        lifespan=lifespan,
    )


async def serve(settings: Settings) -> int:
    composition = await compose(settings)
    try:
        server = uvicorn.Server(
            uvicorn.Config(
                build_app(composition),
                host=settings.host,
                port=settings.port,
                log_level="info",
                access_log=False,
                server_header=False,
                timeout_graceful_shutdown=STREAM_GRACE_S,
            )
        )
        for line in introduction(settings):
            print(line, file=sys.stderr)
        # uvicorn raises the signal again once it has stopped. By then nothing is left to do.
        for stop in (signal.SIGTERM, signal.SIGINT):
            signal.signal(stop, lambda *_: None)
        await server.serve()
        return 0 if server.started else 1
    finally:
        # A second Ctrl-C makes uvicorn skip the lifespan, and children must not outlive us.
        await composition.close()


def introduction(settings: Settings) -> list[str]:
    what = {
        Mode.REHEARSAL: "Rehearsal: real measurements on this machine, patches prepared in "
        "advance, no model asked and no cloud.",
        Mode.LOCAL: "Local mode: experiments run on this machine and are not isolated from it.",
        Mode.SPRITES: "Sprites mode: approved experiments create Sprites and use Fly.io credit.",
    }
    host = f"[{settings.host}]" if ":" in settings.host else settings.host
    lines = [what[settings.mode], f"Data: {settings.data_dir}", f"http://{host}:{settings.port}"]
    if settings.passphrase_sha256 is None:
        lines.append(
            "Nobody can sign in, because LASTFIX_OWNER_PASSPHRASE_SHA256 is not set. "
            "Only the public page works. `python -m lastfix hash-passphrase` makes one."
        )
    if not settings.web_dir.is_dir():
        lines.append("The web pages are not built, so only the API answers. See docs/RUNNING.md.")
    if not settings.loopback and not settings.secure_cookies:
        lines.append("The sign-in cookie would travel over plain http. Use this only behind TLS.")
    return lines
