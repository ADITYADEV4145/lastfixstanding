from __future__ import annotations

import math
from collections.abc import Sequence

from ..contracts.models import CaseResult, LatencySummary, MetricId, MetricValue, PatchArtifact

MIN_FOR_P50 = 10
MIN_FOR_P95 = 40
CONFIDENT = 100

_SAMPLES = "latency samples ms: "
UNITS = {
    MetricId.P50_LATENCY_MS: "ms",
    MetricId.P95_LATENCY_MS: "ms",
    MetricId.THROUGHPUT_RPS: "requests/s",
    MetricId.PATCH_LINES: "lines",
}


def percentile(ordered: Sequence[float], share: float) -> float:
    """Nearest rank, so the value is always one that was measured."""
    return ordered[max(0, math.ceil(share * len(ordered)) - 1)]


def summarise_latency(samples: Sequence[float]) -> LatencySummary:
    ordered = sorted(samples)
    count = len(ordered)
    return LatencySummary(
        samples=count,
        p50_ms=round(percentile(ordered, 0.50), 2) if count >= MIN_FOR_P50 else None,
        p95_ms=round(percentile(ordered, 0.95), 2) if count >= MIN_FOR_P95 else None,
        max_ms=round(ordered[-1], 2) if ordered else None,
        low_confidence=count < CONFIDENT,
    )


def encode_samples(samples: Sequence[float]) -> str:
    """Raw samples travel in the evidence, so percentiles can be pooled and checked later."""
    text = _SAMPLES + " ".join(f"{s:.1f}" for s in samples)
    return text if len(text) <= 1_000 else ""


def decode_samples(evidence: Sequence[str]) -> list[float]:
    for line in evidence:
        if line.startswith(_SAMPLES):
            return [float(part) for part in line.removeprefix(_SAMPLES).split()]
    return []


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

    samples = [s for r in results for s in decode_samples(r.evidence)]
    summary = summarise_latency(samples)
    value = summary.p50_ms if metric is MetricId.P50_LATENCY_MS else summary.p95_ms
    if metric is MetricId.THROUGHPUT_RPS:
        seconds = sum(r.duration_ms for r in results) / 1000
        value = round(len(samples) / seconds, 2) if samples and seconds else None
    return MetricValue(
        metric=metric,
        value=value,
        unit=unit,
        samples=len(samples),
        low_confidence=summary.low_confidence,
    )
