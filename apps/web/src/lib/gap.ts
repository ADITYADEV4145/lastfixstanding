import type { CandidateSummary, Objective } from "@/api/types";
import { metricOf } from "./decision";

export interface GapScale {
  max: number;
  ticks: number[];
  even: { from: number; to: number } | null;
}

export function niceStep(max: number): number {
  const rough = max / 4;
  const power = 10 ** Math.floor(Math.log10(rough));
  const unit = [1, 2, 2.5, 5, 10].find((u) => u * power >= rough) ?? 10;
  return unit * power;
}

/** The band is the range the plan calls even: anything inside it does not beat the best fix. */
export function gapScale(objective: Objective, summaries: CandidateSummary[]): GapScale | null {
  const valueOf = (s: CandidateSummary) => metricOf(s, objective.metric)?.value ?? null;
  const values = summaries.map(valueOf).filter((v): v is number => v !== null && v >= 0);
  if (values.length === 0) return null;
  const qualified = summaries
    .filter((s) => s.qualified)
    .map(valueOf)
    .filter((v): v is number => v !== null);
  const share = (objective.noise_floor_pct ?? 0) / 100;
  const best = qualified.length
    ? objective.direction === "maximize"
      ? Math.max(...qualified)
      : Math.min(...qualified)
    : null;
  const even =
    best === null || share === 0
      ? null
      : objective.direction === "maximize"
        ? { from: best * (1 - share), to: best }
        : { from: best, to: best * (1 + share) };
  const top = Math.max(...values, even?.to ?? 0) || 1;
  const step = niceStep(top);
  const max = Math.ceil((top * 1.02) / step) * step;
  const ticks = Array.from({ length: Math.round(max / step) + 1 }, (_, i) =>
    Number((i * step).toFixed(6)),
  );
  return { max, ticks, even };
}
