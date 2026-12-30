import { useId } from "react";
import type { Verdict } from "@/api/types";
import type { LaneTone } from "@/lib/lanes";
import { fitDash, type Path } from "@/lib/plot";
import type { LaneRun, Mark } from "@/lib/run";
import { toneColor, toneDash } from "../glyphs";

/**
 * A line that grows. The dashes of a lane stand still while a mask uncovers it, so a dashed line
 * and a solid one grow alike.
 */
export function Line({
  d,
  length,
  shown,
  tone,
  pieces,
  halo = d,
  weight = 3,
  still = false,
}: Path & {
  shown: number;
  tone: LaneTone;
  /** The parts to draw, when the line is interrupted. */
  pieces?: Path[];
  /** The part that keeps other lines at a distance. */
  halo?: string;
  weight?: number;
  still?: boolean;
}) {
  const id = useId();
  const line = (
    <>
      <path d={halo} stroke="var(--color-ink)" strokeWidth={weight * 3} />
      {(pieces ?? [{ d, length }]).map((piece) => (
        <path
          key={piece.d}
          d={piece.d}
          stroke={toneColor[tone]}
          strokeWidth={weight}
          strokeDasharray={fitDash(toneDash[tone], piece.length)}
        />
      ))}
    </>
  );
  if (still) return line;
  return (
    <>
      <mask id={id} maskUnits="userSpaceOnUse" x="-20" y="-20" width="4000" height="4000">
        <path
          d={d}
          className="draw"
          stroke="#fff"
          strokeWidth={weight * 3 + 2}
          strokeDasharray={`${length} ${length + 40}`}
          strokeDashoffset={length - shown}
          style={{ "--length": length } as React.CSSProperties}
        />
      </mask>
      <g mask={`url(#${id})`}>{line}</g>
    </>
  );
}

const TALLEST = 22;

/** One test on one lane. A column of small bars, one for each trial, lying across the line. */
export function MarkShape({
  mark,
  at,
  across,
  pitch,
  tone,
  size = TALLEST,
}: {
  mark: Mark;
  at: number;
  across: number;
  pitch: number;
  tone: LaneTone;
  size?: number;
}) {
  const { trials, worst, late } = mark;
  if (!worst) return null;
  const gap = size > 14 ? 1.5 : 1;
  const bar = (size - gap * (trials.length - 1)) / trials.length;
  const wide = Math.max(3, Math.min(pitch > 14 ? pitch - 5 : pitch * 0.8, size + 1));
  const top = across - size / 2;
  // Blocks side by side leave no room for the line. With more room it comes back between them.
  const back = pitch > 30 ? wide + 8 : pitch;
  const color = late ? "var(--color-edge)" : toneColor[tone];
  if (worst === "pass" && trials.every((t) => t === "pass"))
    return (
      <g className="settle">
        <path d={`M${at} ${across - size * 0.36}v${size * 0.72}`} stroke="var(--color-ink)" strokeWidth={size > 14 ? 9 : 4} />
        <path d={`M${at} ${across - size * 0.36}v${size * 0.72}`} stroke={color} strokeWidth={size > 14 ? 3 : 2} />
      </g>
    );
  const cell = (verdict: Verdict | null, i: number) => {
    const y = top + i * (bar + gap);
    if (verdict === null)
      return <path key={i} d={`M${at - 3} ${y + bar / 2}h6`} stroke="var(--color-edge)" strokeWidth="1" opacity="0.6" />;
    if (verdict === "pass")
      return <rect key={i} className="settle" x={at - 1.5} y={y} width="3" height={bar} fill={color} />;
    const box = { x: at - wide / 2, y, width: wide, height: bar };
    if (verdict === "fail" && !late)
      return <rect key={i} className="settle" {...box} fill="var(--color-fail)" />;
    return (
      <rect
        key={i}
        className="settle"
        x={box.x + 0.75}
        y={y + 0.75}
        width={wide - 1.5}
        height={bar - 1.5}
        fill="var(--color-ink)"
        stroke={verdict === "fail" ? "var(--color-fail)" : "var(--color-hold)"}
        strokeWidth={late ? 1 : 1.5}
        opacity={late ? 0.8 : 1}
      />
    );
  };
  return (
    <g>
      <rect x={at - back / 2} y={top - 1} width={back} height={size + 2} fill="var(--color-ink)" />
      {trials.map(cell)}
    </g>
  );
}

/** What is left of a lane after it stopped: a faint thread through the tests that still ran. */
export function Marks({
  run,
  at,
  across,
  pitch,
  size,
  over,
}: {
  run: LaneRun;
  at: number[];
  across: number;
  pitch: number;
  size?: number;
  /** The run has ended, so a test without a result will not get one. */
  over: boolean;
}) {
  const { marks, stop, lane } = run;
  const last = marks.findLastIndex((m) => m.worst);
  const from = stop ? (at[stop.index] ?? 0) + pitch / 2 : 0;
  const to = (at[last] ?? 0) + pitch / 2;
  return (
    <>
      {stop && last > stop.index && (
        <path
          d={`M${from} ${across}H${to}`}
          stroke="var(--color-edge)"
          strokeWidth="1"
          strokeDasharray="1 4"
        />
      )}
      {marks.map((mark, i) =>
        mark.worst ? (
          <MarkShape key={i} mark={mark} at={at[i] ?? 0} across={across} pitch={pitch} tone={lane.tone} size={size} />
        ) : over ? (
          <path key={i} d={`M${(at[i] ?? 0) - pitch * 0.13} ${across}h${pitch * 0.26}`} stroke="var(--color-edge)" strokeWidth="1.5" />
        ) : null,
      )}
    </>
  );
}
