from __future__ import annotations

import hashlib
import json
from typing import Any

from ..contracts.models import ExperimentSpec


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical_json(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def spec_digest(spec: ExperimentSpec) -> str:
    """The owner approves this digest, so any later change to the plan voids the approval."""
    return sha256_bytes(canonical_json(spec.approval_digest_payload()))
