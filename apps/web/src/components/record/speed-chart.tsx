import Link from "next/link";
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
  href,
}: {
  comparison: ComparisonView;
  lanes: Lane[];
  decision: Decision | null;
  href: (caseId: string) => string;
}) {
  const scale = speedOf(comparison, lanes);
  if (!scale) return null;
  const trials = Math.max(...scale.rows.map((r) => r.trials.length));
  if (trials < 3)
    return (
      <div>
        <h2 className="figure text-head-m">Response times</h2>
        <p className="mt-1 max-w-[62ch] text-dim">
          They were measured in {trials === 1 ? "one trial" : "two trials"}, which is too few to compare fixes on
          speed. No ranking is shown.
        </p>
      </div>
    );
  const qualified = new Set(
    lanes
      .filter((l) => decision?.candidates.some((c) => c.candidate_id === l.id && c.qualified))
      .map((l) => l.tag),
  );
  const timed = comparison.cases.find((c) => c.latency_eligible)?.case_id ?? "";
  const at = (value: number) => (value / scale.max) * 100;
  return (
    <figure>
      <figcaption className="mb-4 max-w-[62ch]">
        <span className="figure block text-head-m">Response times</span>
        <span className="mt-1 block text-note text-dim">
          By trial, in milliseconds. Each thin line is one request and each row is one trial. The
          tall mark is the p95 of that trial: 95 of 100 requests were at least this fast.
        </span>
      </figcaption>
      <ul className="space-y-5">
        {scale.rows.map((row) => (
          <li key={row.lane.id} className="grid grid-cols-[2rem_minmax(0,1fr)] gap-x-4 pr-3">
            <LaneTag tag={row.lane.tag} tone={row.lane.tone} size="lg" />
            <div className="min-w-0">
              <p className="mb-1.5 flex flex-wrap justify-between gap-x-4 text-note">
                <span className="font-bold">{row.lane.title}</span>
                <Link href={href(timed)} className="tabular-nums link">
                  p95 {row.trials.map((t) => (t.p95 === null ? "not measured" : Math.round(t.p95))).join(", ")} ms
                </Link>
              </p>
              <svg
                viewBox={`0 0 100 ${row.trials.length * ROW}`}
                preserveAspectRatio="none"
                width="100%"
                height={row.trials.length * ROW}
                className="block border-l border-edge"
                aria-hidden="true"
              >
                {scale.ticks.slice(1, -1).map((tick) => (
                  <path
                    key={tick}
                    d={`M${at(tick)} 0V${row.trials.length * ROW}`}
                    stroke="var(--color-rule)"
                    strokeWidth="1"
                    vectorEffect="non-scaling-stroke"
                  />
                ))}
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
      <div className="mt-2 grid grid-cols-[2rem_minmax(0,1fr)] gap-x-4 pr-3" aria-hidden="true">
        <span />
        <div className="relative h-5 text-note text-dim tabular-nums">
          {scale.ticks.map((tick, i) => (
            <span
              key={tick}
              className={`absolute ${i === 0 ? "" : "-translate-x-1/2"}`}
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
          <p key={pair.join()} className="mt-3 max-w-[62ch] text-note">
            The trials of fixes {joinWords(pair)} overlap, so on speed they count as even.
          </p>
        ))}
    </figure>
  );
}
