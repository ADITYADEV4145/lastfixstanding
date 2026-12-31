from __future__ import annotations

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


def run_policy(allowed_hosts: Sequence[str] = ()) -> list[dict[str, str]]:
    """Nothing leaves the sandbox except to the hosts named here."""
    rules = [{"domain": "*", "action": "deny"}]
    return rules + [{"domain": host, "action": "allow"} for host in allowed_hosts]


def app_service(lane: int) -> tuple[str, int]:
    """Copies of the application that run side by side in one Sprite each need their own port."""
    return (APP_SERVICE if lane == 0 else f"{APP_SERVICE}-{lane + 1}"), APP_PORT + lane


def app_services() -> dict[str, dict[str, Any]]:
    lanes = [app_service(lane) for lane in range(MAX_LANES)]
    return {name: {"endpoint": {"port": port, "protocol": "http"}} for name, port in lanes}


def service_url(service: str, sprite: str) -> str:
    """The documented address of an HTTP service on another Sprite. It only works with a grant."""
    label = f"{service}--{sprite}"
    if len(label) > 63:
        raise LifecycleError(f"{label} is too long for a host name")
    return f"http://{label}.sprite.internal"


def authoriser_url(hub: str = HUB) -> str:
    return service_url(AUTHORISER_SERVICE, hub)
