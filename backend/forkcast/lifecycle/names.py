from __future__ import annotations

import re
from collections.abc import Mapping

from ..contracts.interfaces import LifecycleError
from ..contracts.models import SandboxRef

HUB = "forkcast-hub"
PREFIX = "fcx-"
SHORT: Mapping[str, str] = {
    "template": "tmpl",
    "control": "ctrl",
    "candidate": "cand",
    "evaluation": "eval",
}
MAX_NAME = 63


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _experiment(experiment_id: str) -> str:
    part = slug(experiment_id)
    if not part:
        raise LifecycleError("the experiment id has no usable characters")
    return part


def experiment_label(experiment_id: str) -> str:
    return f"forkcast-{_experiment(experiment_id)}"


def role_prefix(role: str, experiment_id: str) -> str:
    return f"{PREFIX}{SHORT[role]}-{_experiment(experiment_id)}"


def sandbox_name(role: str, experiment_id: str, name: str = "") -> str:
    """Role first, so that a connector policy can admit candidates by prefix and nobody else.

    `name` is either the whole name, which then has to carry this role and experiment, or only
    its last part.
    """
    prefix = role_prefix(role, experiment_id)
    wanted = slug(name)
    if wanted in ("", prefix, slug(role)):
        full = prefix
    elif wanted.startswith(f"{prefix}-"):
        full = wanted
    elif wanted.startswith(PREFIX) or wanted == HUB:
        raise LifecycleError(f"{wanted} is not a name for a {role} of {experiment_id}")
    else:
        full = f"{prefix}-{wanted}"
    if len(full) > MAX_NAME:
        raise LifecycleError(f"the sandbox name is longer than {MAX_NAME} characters: {full}")
    return full


def in_namespace(ref: SandboxRef) -> bool:
    return belongs(ref.name, ref.experiment_id, ref.role)


def belongs(name: str, experiment_id: str, role: str | None = None) -> bool:
    roles = [role] if role else list(SHORT)
    prefixes = [role_prefix(r, experiment_id) for r in roles]
    return any(name == p or name.startswith(f"{p}-") for p in prefixes)
