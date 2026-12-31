from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class EngineConfig:
    """Operator limits. The caps can only shorten what the owner approved, never extend it."""

    retry_attempts: int = 3
    retry_base_s: float = 0.5
    lifecycle_timeout_s: float = 180
    prepare_timeout_s: float = 600
    stop_grace_s: float = 30
    wall_clock_cap_s: float | None = None
    worker_cap_s: float | None = None
    max_active_experiments: int = 1
    max_counterexamples: int = 5
    max_patch_bytes: int = 1_000_000
    parallel_evaluation: bool | None = None
    challenges_per_day: int = 5
