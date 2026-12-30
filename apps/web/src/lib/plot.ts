import type { Column, Run } from "./run";

/**
 * Where everything in the drawing sits. `along` follows the work from the saved computer to the
 * result, `across` goes from lane to lane. The wide drawing runs to the right and the upright one
 * runs down the page, from the same numbers.
 */
export interface Plot {
  along: number;
  across: number;
  trunk: { across: number; from: number; to: number };
  lanes: {
    across: number;
    write: { leave: number; patch: number };
    test: { leave: number; ring: number };
  }[];
  /** Middle of each test, along the line. */
  marks: number[];
  pitch: number;
  /** Where each group of tests begins. */
  bounds: number[];
  end: number;
}

export const CURVE = 14;
const HALF = 0.5;

export function spreadColumns(columns: Column[], from: number, pitch: number, gap: number) {
  let at = from;
  const bounds: number[] = [];
  const marks = columns.map((column, i) => {
    const before = columns[i - 1];
    if (before && before.stage !== column.stage) at += gap;
    if (before?.stage !== column.stage) bounds.push(at);
    const middle = at + pitch / 2;
    at += pitch;
    return Math.floor(middle) + HALF;
  });
  return { marks, bounds, end: at };
}

export const WIDE = { frame: 44, trunk: 22.5, label: 36, outcome: 188, outcomeLow: 264 };

export function widePlot(run: Run, width: number, low: boolean): Plot & { label: number; outcome: number; tag: number } {
  const n = run.lanes.length;
  const fixes = n - 1;
  const count = run.columns.length;
  const gaps = Math.max(0, run.stages.length - 1);
  const outcome = width - (low && width > 1200 ? WIDE.outcomeLow : WIDE.outcome);
  const branch = 176.5;
  const tag = branch + Math.max(1, fixes) * 8 + 8;
  const label = tag + WIDE.label;
  const gap = 28;
  const room = outcome - 20 - (label + 210 + 116) - gaps * gap;
  const pitch = Math.max(14, Math.min(28, Math.floor(room / Math.max(1, count))));
  const start = Math.min(outcome - 20 - count * pitch - gaps * gap, outcome - 20 - 160);
  const { marks, bounds } = spreadColumns(run.columns, start, pitch, gap);
  const ring = start - 22;
  const leave = Math.floor(ring - n * 8 - 14) + HALF;
  const patch = leave - 46;
  const letters = (patch - label - 20) / 7.8;
  const wraps = run.lanes.some((l) => l.lane.title.length > letters || (l.outcome?.detail.length ?? 0) > 50);
  const row = low ? 68 : wraps ? 98 : 80;
  const first = WIDE.trunk + (low ? 48 : 56);
  return {
    along: width,
    across: first + (n - 1) * row + 62,
    trunk: { across: WIDE.trunk, from: WIDE.frame, to: outcome - 20 },
    lanes: run.lanes.map((_, i) => ({
      across: first + i * row,
      write: { leave: branch + (n - 1 - i) * 8, patch },
      test: { leave: leave + (n - 1 - i) * 8, ring },
    })),
    marks,
    pitch,
    bounds,
    end: outcome - 20,
    tag,
    label,
    outcome,
  };
}

export const TALL = { trunk: 21.5, frame: 44, fix: 80, heading: 44, test: 44 };

export function tallPlot(run: Run, lane: number): Plot & { text: number; fixes: number[]; headings: number[] } {
  const n = run.lanes.length;
  const top = TALL.frame + 12;
  const fixes = run.lanes.slice(1).map((_, i) => top + i * TALL.fix);
  const written = top + (n - 1) * TALL.fix;
  const leave = Math.floor(written + 10) + HALF;
  const ring = leave + n * 8 + 14;
  const start = ring + 18;
  const { marks, bounds } = spreadColumns(run.columns, start + TALL.heading, TALL.test, TALL.heading);
  const last = (marks.at(-1) ?? start) + TALL.test / 2;
  return {
    along: last + 28,
    across: TALL.trunk + n * lane + 14,
    trunk: { across: TALL.trunk, from: TALL.frame, to: last + 14 },
    lanes: run.lanes.map((_, i) => ({
      across: Math.round(TALL.trunk + (i + 1) * lane) + HALF,
      write: { leave: (fixes[i - 1] ?? 0) + 14.5, patch: (fixes[i - 1] ?? 0) + 60.5 },
      test: { leave: leave + (n - 1 - i) * 8, ring },
    })),
    marks,
    pitch: TALL.test,
    bounds,
    end: last + 14,
    text: TALL.trunk + n * lane + 26,
    fixes,
    headings: bounds.map((b) => b - TALL.heading),
  };
}

export interface Path {
  d: string;
  length: number;
}

const straight = (across: number, from: number, to: number): Path => ({
  d: `M${from} ${across}H${to}`,
  length: Math.max(0, to - from),
});

/** A line that leaves the trunk, turns, and runs along its lane. */
export function branchPath(from: number, leave: number, across: number, to: number) {
  const r = Math.min(CURVE, Math.abs(across - from) / 2);
  const start = `M${leave - r} ${from}A${r} ${r} 0 0 1 ${leave} ${from + r}`;
  const rest = `V${across - r}A${r} ${r} 0 0 0 ${leave + r} ${across}H${to}`;
  const turn = Math.PI * r + (across - from - 2 * r);
  return {
    d: start + rest,
    /** Without the first curve, where neighbours leave the trunk together. */
    clear: `M${leave} ${from + r}${rest}`,
    length: turn + (to - leave - r),
    until: (at: number) => turn + Math.max(0, at - leave - r),
  };
}

/** The pieces of a lane between its marks, so that a dashed line meets every mark with a whole dash. */
export function piecesOf(across: number, from: number, to: number, marks: number[], gap: number): Path[] {
  const stops = marks.filter((m) => m > from && m < to);
  return [from - gap, ...stops, to + gap].flatMap((at, i, all) => {
    const next = all[i + 1];
    return next === undefined || next - at <= 2 * gap ? [] : [straight(across, at + gap, next - gap)];
  });
}

/** Stretches a dash pattern a little so that the line starts and ends with a dash. */
export function fitDash(pattern: string | undefined, length: number): string | undefined {
  if (!pattern) return undefined;
  const [dash = 1, gap = 1] = pattern.split(" ").map(Number);
  const gaps = Math.max(1, Math.round((length - dash) / (dash + gap)));
  const scale = length / (gaps * (dash + gap) + dash);
  return `${(dash * scale).toFixed(3)} ${(gap * scale).toFixed(3)}`;
}
