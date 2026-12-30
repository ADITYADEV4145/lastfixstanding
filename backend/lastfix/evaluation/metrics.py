from __future__ import annotations

import math
from collections.abc import Sequence

from ..contracts.models import CaseResult, LatencySummary, MetricId, MetricValue, PatchArtifact

MIN_FOR_P50 = 10
MIN_FOR_P95 = 40
CONFIDENT = 100

UNITS = {
    MetricId.P50_LATENCY_MS: "ms",
    MetricId.P95_LATENCY_MS: "ms",
    MetricId.THROUGHPUT_RPS: "requests/s",
    MetricId.PATCH_LINES: "lines",
}


def percentile(ordered: Sequence[float], share: float) -> float:
    """Nearest rank, so the value is always one that was measured."""
    return ordered[max(0, math.ceil(share * len(ordered)) - 1)]


def _at(samples: Sequence[float], share: float, minimum: int) -> float | None:
    return round(percentile(sorted(samples), share), 2) if len(samples) >= minimum else None


def summarise_latency(samples: Sequence[float]) -> LatencySummary:
    """One trial. The values stay in the order they were measured, so anyone can pool them."""
    return LatencySummary(
        samples=len(samples),
        p50_ms=_at(samples, 0.50, MIN_FOR_P50),
        p95_ms=_at(samples, 0.95, MIN_FOR_P95),
        max_ms=round(max(samples), 2) if samples else None,
        low_confidence=len(samples) < CONFIDENT,
        values_ms=[round(value, 2) for value in samples],
    )


def measure(
    metric: MetricId, results: Sequence[CaseResult], patch: PatchArtifact | None
) -> MetricValue:
    """`results` are one candidate's latency-eligible trials."""
    unit = UNITS[metric]
    if metric is MetricId.PATCH_LINES:
        if patch is None:
            return MetricValue(metric=metric, value=None, unit=unit, samples=0)
        lines = patch.lines_added + patch.lines_removed
        return MetricValue(metric=metric, value=lines, unit=unit, samples=1, low_confidence=False)

    samples = [value for r in results if r.latency for value in r.latency.values_ms]
    if metric is MetricId.THROUGHPUT_RPS:
        seconds = sum(r.duration_ms for r in results) / 1000
        value = round(len(samples) / seconds, 2) if samples and seconds else None
    elif metric is MetricId.P50_LATENCY_MS:
        value = _at(samples, 0.50, MIN_FOR_P50)
    else:
        value = _at(samples, 0.95, MIN_FOR_P95)
    return MetricValue(
        metric=metric,
        value=value,
        unit=unit,
        samples=len(samples),
        low_confidence=len(samples) < CONFIDENT,
    )
