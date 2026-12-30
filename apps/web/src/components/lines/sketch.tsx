import type { ExperimentView } from "@/api/types";
import { fitDash } from "@/lib/plot";
import { sketchOf, sketchWords } from "@/lib/sketch";
import { toneColor, toneDash } from "../glyphs";

const WIDTH = 176;
const ROW = 12;
const START = 36.5;

/** An experiment at the size of a word: a line for each fix, ending where the fix ended. */
export function SketchOf({ view }: { view: ExperimentView }) {
  const sketches = sketchOf(view);
  const height = sketches.length * ROW;
  const forked = sketches.some((s) => s.written > 0);
  if (!forked) return <span className="text-note text-dim">Nothing forked yet</span>;
  return (
    <>
      <svg width={WIDTH} height={height} viewBox={`0 0 ${WIDTH} ${height}`} fill="none" aria-hidden="true" className="block">
        {sketches.map(({ lane, written, tested, end }, i) => {
          const y = i * ROW + 5.5;
          const edge = WIDTH - 8;
          const to =
            tested === null ? 4 + (START - 12) * written : START + 6 + (edge - START - 6) * tested;
          if (!written) return null;
          const from = tested === null ? 0 : START;
          const line = (a: number, b: number) =>
            b > a ? (
              <path
                key={a}
                d={`M${a} ${y}H${b}`}
                stroke={toneColor[lane.tone]}
                strokeWidth="3"
                strokeDasharray={fitDash(toneDash[lane.tone], b - a)}
              />
            ) : null;
          return (
            <g key={lane.id}>
              {tested !== null && line(0, START - 8)}
              {tested !== null && <circle cx={START - 4} cy={y} r="2.5" stroke="var(--color-paper)" strokeWidth="1.5" />}
              {line(from, end === "through" ? WIDTH : to)}
              {(end === "broke" || end === "refused") && <path d={`M${to} ${y - 4.5}h9v9h-9z`} fill="var(--color-fail)" />}
              {end === "unsure" && (
                <path d={`M${to + 1} ${y - 3.5}h7v7h-7z`} stroke="var(--color-hold)" strokeWidth="1.5" />
              )}
              {end === "cancelled" && <path d={`M${to} ${y - 4.5}v9`} stroke="var(--color-edge)" strokeWidth="3" />}
            </g>
          );
        })}
      </svg>
      <span className="sr-only">
        {sketches.map((s) => `Fix ${s.lane.tag} ${sketchWords[s.end]}`).join(", ")}
      </span>
    </>
  );
}
