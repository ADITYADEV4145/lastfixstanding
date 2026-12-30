from __future__ import annotations

import re

from ..contracts.interfaces import LifecycleError
from ..contracts.models import SandboxRef

PREFIX = "forkcast-"


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def experiment_prefix(experiment_id: str) -> str:
    part = slug(experiment_id)
    if not part:
        raise LifecycleError("the experiment id has no usable characters")
    return f"{PREFIX}{part}"


def sandbox_name(name: str, experiment_id: str) -> str:
    """The project prefix, the experiment, then whatever the caller called it."""
    prefix = experiment_prefix(experiment_id)
    wanted = slug(name)
    if wanted == prefix or wanted.startswith(f"{prefix}-"):
        full = wanted
    else:
        rest = wanted.removeprefix(PREFIX).removeprefix(slug(experiment_id)).strip("-")
        full = f"{prefix}-{rest}" if rest else prefix
    if len(full) > 63:
        raise LifecycleError(f"the sandbox name is longer than 63 characters: {full}")
    return full


def in_namespace(ref: SandboxRef) -> bool:
    prefix = experiment_prefix(ref.experiment_id)
    return ref.name == prefix or ref.name.startswith(f"{prefix}-")
