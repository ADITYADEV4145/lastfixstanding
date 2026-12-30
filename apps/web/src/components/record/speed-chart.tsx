import type { ComparisonView, Decision } from "@/api/types";
import { joinWords } from "@/lib/format";
import type { Lane } from "@/lib/lanes";
import { speedOf } from "@/lib/speed";
import { LaneTag, toneColor } from "../glyphs";

const ROW = 16;

/** One tick for each request that was timed, one row for each trial. Nothing is averaged away. */
export function SpeedChart({
  comparison,
  lanes,
  decision,
}: {
  comparison: ComparisonView;
  lanes: Lane[];
  decision: Decision | null;
}) {
  const scale = speedOf(comparison, lanes);
  if (!scale) return null;
  const qualified = new Set(
    lanes
      .filter((l) => decision?.candidates.some((c) => c.candidate_id === l.id && c.qualified))
      .map((l) => l.tag),
  );
  const at = (value: number) => (value / scale.max) * 100;
  return (
    <figure>
      <figcaption className="mb-5 max-w-[62ch]">
        <span className="figure block text-[1.75rem]">Response times</span>
        <span className="mt-1 block text-sm text-dim">
          Each thin line is one request, each row one trial, in milliseconds. The tall mark is the
          p95: 95 of 100 requests were at least this fast.
        </span>
      </figcaption>
      <ul className="space-y-5">
        {scale.rows.map((row) => (
          <li key={row.lane.id} className="grid grid-cols-[2rem_minmax(0,1fr)] gap-x-4">
            <LaneTag tag={row.lane.tag} tone={row.lane.tone} />
            <div className="min-w-0">
              <p className="mb-1.5 flex flex-wrap justify-between gap-x-4 text-sm">
                <span className="font-bold">{row.lane.title}</span>
                <span className="tabular-nums">
                  p95 {row.trials.map((t) => (t.p95 === null ? "not measured" : Math.round(t.p95))).join(", ")} ms
                </span>
              </p>
              <svg
                viewBox={`0 0 100 ${row.trials.length * ROW}`}
                preserveAspectRatio="none"
                width="100%"
                height={row.trials.length * ROW}
                className="block border-l border-edge"
                aria-hidden="true"
              >
                {row.trials.map((t, i) => (
                  <g key={t.trial} stroke={toneColor[row.lane.tone]} vectorEffect="non-scaling-stroke">
                    {t.values.map((v, n) => (
                      <path
                        key={n}
                        d={`M${at(v)} ${i * ROW + 4}v8`}
                        strokeWidth="1.5"
                        opacity="0.75"
                        vectorEffect="non-scaling-stroke"
                      />
                    ))}
                    {t.p95 !== null && (
                      <path
                        d={`M${at(t.p95)} ${i * ROW + 1}v14`}
                        stroke="var(--color-paper)"
                        strokeWidth="3"
                        vectorEffect="non-scaling-stroke"
                      />
                    )}
                  </g>
                ))}
              </svg>
            </div>
          </li>
        ))}
      </ul>
      <div className="mt-2 grid grid-cols-[2rem_minmax(0,1fr)] gap-x-4" aria-hidden="true">
        <span />
        <div className="relative h-5 text-xs text-dim tabular-nums">
          {scale.ticks.map((tick, i) => (
            <span
              key={tick}
              className={`absolute ${
                i === 0 ? "" : i === scale.ticks.length - 1 ? "-translate-x-full" : "-translate-x-1/2"
              }`}
              style={{ left: `${at(tick)}%` }}
            >
              {tick.toLocaleString("en-US")}
            </span>
          ))}
        </div>
      </div>
      {scale.overlaps
        .filter((pair) => pair.every((tag) => qualified.has(tag)))
        .map((pair) => (
          <p key={pair.join()} className="mt-3 max-w-[62ch] text-sm">
            The trials of fixes {joinWords(pair)} overlap, so on speed they count as even.
          </p>
        ))}
    </figure>
  );
}
