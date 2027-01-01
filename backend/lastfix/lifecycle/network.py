from __future__ import annotations

import asyncio
import time
from collections.abc import Mapping, Sequence
from typing import Any

from ..contracts.interfaces import LifecycleError
from .names import HUB

APP_SERVICE = "lastdrop"
APP_PORT = 8000
MAX_LANES = 4
AUTHORISER_SERVICE = "authoriser"
AUTHORISER_PORT = 9100

BUILD_POLICY: tuple[Mapping[str, Any], ...] = (
    {"include": "package-registries"},
    {"include": "source-hosting"},
    # Python itself comes from a GitHub release, and the preset leaves out where those are kept.
    {"domain": "release-assets.githubusercontent.com", "action": "allow"},
)

# New connections one Sprite may open to others, as measured on January 1, 2027: a store of a few
# hundred that fills by about 10 a second. Past it Fly.io resets them, whichever fork they go to.
CONNECTIONS_PER_S = 10.0
CONNECTIONS_STORED = 250.0


class Pace:
    """Keeps count of connections, so that a trial only starts when its own will get through."""

    def __init__(self) -> None:
        self._left, self._seen = CONNECTIONS_STORED, time.monotonic()
        self._turn = asyncio.Lock()

    def _fill(self) -> None:
        now = time.monotonic()
        self._left = min(CONNECTIONS_STORED, self._left + (now - self._seen) * CONNECTIONS_PER_S)
        self._seen = now

    def spend(self, count: int) -> None:
        self._fill()
        self._left -= count

    def empty(self) -> None:
        """The store held less than we thought, because something else had used it."""
        self._fill()
        self._left = min(self._left, 0.0)

    async def room(self, count: int) -> None:
        async with self._turn:
            self._fill()
            while self._left < count:
                await asyncio.sleep((count - self._left) / CONNECTIONS_PER_S)
                self._fill()


def run_policy(allowed_hosts: Sequence[str] = ()) -> list[dict[str, str]]:
    """Nothing leaves the sandbox except to the hosts named here."""
    rules = [{"domain": "*", "action": "deny"}]
    return rules + [{"domain": host, "action": "allow"} for host in allowed_hosts]


def app_service(lane: int) -> tuple[str, int]:
    """Copies of the application that run side by side in one Sprite each need their own port."""
    return (APP_SERVICE if lane == 0 else f"{APP_SERVICE}-{lane + 1}"), APP_PORT + lane


def raw_service(port: int) -> dict[str, dict[str, Any]]:
    """A plain byte stream. Fly.io's handling of HTTP services answers 502 in the application's
    place past 16 open requests and when the application dies, as seen on January 1, 2027.
    """
    return {"endpoint": {"port": port, "protocol": "tcp"}}


def app_services() -> dict[str, dict[str, Any]]:
    lanes = [app_service(lane) for lane in range(MAX_LANES)]
    return {name: raw_service(port) for name, port in lanes}


def service_url(service: str, sprite: str, port: int) -> str:
    """The documented address of a TCP service on another Sprite. It only works with a grant."""
    label = f"{service}--{sprite}"
    if len(label) > 63:
        raise LifecycleError(f"{label} is too long for a host name")
    return f"http://{label}.sprite.internal:{port}"


def authoriser_url(hub: str = HUB) -> str:
    return service_url(AUTHORISER_SERVICE, hub, AUTHORISER_PORT)
