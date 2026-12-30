import type { ComparisonView } from "@/api/types";
import { niceStep } from "./gap";
import type { Lane } from "./lanes";

export interface SpeedRow {
  lane: Lane;
  trials: { trial: number; values: number[]; p95: number | null }[];
  low: number | null;
  high: number | null;
}

export interface SpeedScale {
  rows: SpeedRow[];
  max: number;
  ticks: number[];
  /** Pairs of fixes whose trial values overlap, by letter. */
  overlaps: [string, string][];
}

/** Every single response time the run recorded, for tests that are meant to be timed. */
export function speedOf(comparison: ComparisonView, lanes: Lane[]): SpeedScale | null {
  const timed = new Set(comparison.cases.filter((c) => c.latency_eligible).map((c) => c.case_id));
  const rows = lanes
    .map((lane): SpeedRow => {
      const trials = comparison.results
        .filter((r) => r.candidate_id === lane.id && timed.has(r.case_id))
        .flatMap((r) =>
          r.latency?.values_ms?.length
            ? [{ trial: r.trial, values: r.latency.values_ms, p95: r.latency.p95_ms ?? null }]
            : [],
        );
      const tops = trials.flatMap((t) => t.p95 ?? []);
      return {
        lane,
        trials,
        low: tops.length ? Math.min(...tops) : null,
        high: tops.length ? Math.max(...tops) : null,
      };
    })
    .filter((r) => r.trials.length > 0);
  if (rows.length === 0) return null;
  const top = Math.max(...rows.flatMap((r) => r.trials.flatMap((t) => t.values)));
  const step = niceStep(top);
  const max = Math.ceil((top * 1.01) / step) * step;
  const fixes = rows.filter((r) => r.lane.id !== "control");
  const overlaps = fixes.flatMap((a, i) =>
    fixes.slice(i + 1).flatMap((b): [string, string][] =>
      a.low !== null && b.low !== null && a.high !== null && b.high !== null &&
      a.low <= b.high && b.low <= a.high
        ? [[a.lane.tag, b.lane.tag]]
        : [],
    ),
  );
  return {
    rows,
    max,
    ticks: Array.from({ length: Math.round(max / step) + 1 }, (_, i) => Number((i * step).toFixed(6))),
    overlaps,
  };
}
