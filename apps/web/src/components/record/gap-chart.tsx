import type { CandidateSummary, Objective } from "@/api/types";
import { metricOf } from "@/lib/decision";
import { formatNumber, plural } from "@/lib/format";
import { gapScale } from "@/lib/gap";
import type { Lane } from "@/lib/lanes";
import { metricWords } from "@/lib/words";
import { LaneTag, toneColor } from "../glyphs";

/** Values sit on one shared axis so that a gap inside the noise band looks like one. */
export function GapChart({
  objective,
  summaries,
  lanes,
}: {
  objective: Objective;
  summaries: CandidateSummary[];
  lanes: Lane[];
}) {
  const scale = gapScale(objective, summaries);
  if (!scale) return null;
  const at = (value: number) => `${(value / scale.max) * 100}%`;
  return (
    <figure>
      <figcaption className="mb-3">
        <span className="font-bold">{metricWords[objective.metric]}</span>
        <span className="block text-sm text-dim">
          {objective.unit}, {objective.direction === "minimize" ? "lower" : "higher"} is better.
          {scale.even &&
            ` The shaded band is the ${objective.noise_floor_pct}% that counts as even with the best qualified fix.`}
        </span>
      </figcaption>
      <div className="grid grid-cols-[auto_minmax(0,1fr)_auto] items-center gap-x-3">
        {summaries.map((summary) => {
          const lane = lanes.find((l) => l.id === summary.candidate_id);
          const metric = metricOf(summary, objective.metric);
          const value = metric?.value ?? null;
          const text = formatNumber(value, objective.unit);
          return (
            <div key={summary.candidate_id} className="contents">
              {lane ? <LaneTag tag={lane.tag} tone={lane.tone} small /> : <span />}
              <div
                className="group relative h-11 border-l border-edge"
                title={`${lane?.title ?? summary.candidate_id}: ${text}, ${plural(metric?.samples ?? 0, "sample")}`}
              >
                {scale.even && (
                  <span
                    aria-hidden="true"
                    className="absolute inset-y-0 border-x border-dashed border-edge bg-raise"
                    style={{
                      left: at(scale.even.from),
                      width: at(scale.even.to - scale.even.from),
                    }}
                  />
                )}
                {value !== null && lane && (
                  <>
                    <span
                      aria-hidden="true"
                      className="absolute top-1/2 left-0 h-0.5 -translate-y-1/2"
                      style={{ width: at(value), background: toneColor[lane.tone] }}
                    />
                    <span
                      aria-hidden="true"
                      className="absolute top-1/2 size-3.5 -translate-1/2 rounded-full ring-2 ring-ink"
                      style={{ left: at(value), background: toneColor[lane.tone] }}
                    />
                  </>
                )}
              </div>
              <span className="text-right text-sm tabular-nums">
                {text}
                {!summary.qualified && value !== null && (
                  <span className="block text-xs text-dim">not eligible</span>
                )}
              </span>
            </div>
          );
        })}
        <span />
        <div aria-hidden="true" className="relative mt-1 h-5 text-xs text-dim tabular-nums">
          {scale.ticks.map((tick, i) => (
            <span
              key={tick}
              className={`absolute ${
                i === 0 ? "" : i === scale.ticks.length - 1 ? "-translate-x-full" : "-translate-x-1/2"
              }`}
              style={{ left: at(tick) }}
            >
              {tick.toLocaleString("en-US")}
            </span>
          ))}
        </div>
        <span />
      </div>
    </figure>
  );
}
