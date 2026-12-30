import { branchPath, type Path, piecesOf, type Plot } from "@/lib/plot";
import type { LaneRun, Run } from "@/lib/run";
import { toneColor, VerdictShape } from "../glyphs";
import { Line, Marks } from "./lane";

/** How far along its lane the line of a test fork has come. */
function headOf(run: LaneRun, plot: Plot, ring: number, last: number, decided: boolean): number {
  const { stop, reach, marks } = run;
  if (stop) return (plot.marks[stop.index] ?? 0) - plot.pitch / 2 + 1;
  if (reach === 0) return ring + 12;
  if (reach === marks.length && decided) return plot.end;
  return Math.max(last, (plot.marks[reach - 1] ?? 0) + plot.pitch / 2);
}

const Head = ({ at, across, tone }: { at: number; across: number; tone: LaneRun["lane"]["tone"] }) => (
  <rect
    className="working travel"
    width="8"
    height="8"
    x="-4"
    y="-4"
    fill={toneColor[tone]}
    style={{ transform: `translate(${at}px, ${across}px)` }}
  />
);

/** Swaps the two directions. Done twice, it puts a sign the right way up again. */
const UPRIGHT = " matrix(0 1 1 0 0 0)";

/** The end of a line that something else than a test has stopped. */
function EndMark({ kind, at, across, turned }: { kind: "error" | "cancelled"; at: number; across: number; turned: boolean }) {
  if (kind === "cancelled")
    return <path d={`M${at} ${across - 8}v16`} stroke="var(--color-edge)" strokeWidth="3" />;
  return (
    <g transform={`translate(${at + 8} ${across})${turned ? UPRIGHT : ""}`}>
      <path d="M-11-9h22v18h-22z" fill="var(--color-ink)" />
      <g transform="translate(-8 -9)" className="text-hold">
        <VerdictShape verdict="infra_error" />
      </g>
    </g>
  );
}

function Patch({ at, across, refused, turned }: { at: number; across: number; refused: boolean; turned: boolean }) {
  return (
    <g transform={`translate(${at} ${across})${turned ? UPRIGHT : ""} translate(-8 -8)`} className="settle">
      <path d="M-3-3h22v22H-3z" fill="var(--color-ink)" />
      {refused ? (
        <g className="text-fail">
          <VerdictShape verdict="fail" />
        </g>
      ) : (
        <>
          <path d="M0 0h16v16H0z" fill="var(--color-paper)" />
          <path d="M4 5.5h8M4 10.5h5" stroke="var(--color-ink)" strokeWidth="2" />
        </>
      )}
    </g>
  );
}

/** The lines themselves. Words and links lie on top of it as ordinary HTML. */
export function Drawing({ run, plot, upright = false }: { run: Run; plot: Plot; upright?: boolean }) {
  const { trunk } = plot;
  const [width, height] = upright ? [plot.across, plot.along] : [plot.along, plot.across];
  const over = run.decided || run.lanes.every((l) => l.testing !== "active" && l.writing !== "active");
  const lowest = (test: (l: LaneRun) => boolean) =>
    plot.lanes[run.lanes.findLastIndex(test)]?.across ?? trunk.across;
  const ringAt = (bound: number) => bound - 12.5;
  const forked = run.lanes.some((l) => l.written || l.forks.length > 0);
  const testing = run.lanes.some((l) => l.forks.length > 0);
  const farthest = !run.saved
    ? trunk.from
    : run.decided
      ? trunk.to
      : Math.max(
          trunk.from + 60,
          forked ? (plot.lanes.at(-1)?.write.leave ?? 0) : 0,
          testing ? (plot.lanes[0]?.test.leave ?? 0) : 0,
          ...run.lanes.flatMap((l) =>
            l.forks.map((f) => (plot.bounds.includes(boundOf(f.before)) && f.before > 0 ? ringAt(boundOf(f.before)) : 0)),
          ),
        );
  function boundOf(before: number) {
    const stage = run.stages.findIndex((s) => s.from === before);
    return stage > 0 ? (plot.bounds[stage] ?? 0) : -1;
  }
  const refork = plot.bounds.slice(1).map((bound) => ({
    at: ringAt(bound),
    to: lowest((l) => l.forks.some((f) => boundOf(f.before) === bound)),
  }));
  return (
    <svg
      width={width}
      height={height}
      viewBox={`0 0 ${width} ${height}`}
      fill="none"
      aria-hidden="true"
      className="absolute top-0 left-0"
    >
      <g transform={upright ? UPRIGHT : undefined}>
        {run.saved && (
          <>
            {refork.map(({ at, to }) =>
              to > trunk.across ? (
                <path
                  key={at}
                  className="settle"
                  d={`M${at} ${trunk.across}V${to}`}
                  stroke="var(--color-paper)"
                  strokeWidth="1"
                  opacity="0.45"
                />
              ) : null,
            )}
          </>
        )}
        {run.lanes.map((lane, i) => {
          const spot = plot.lanes[i];
          if (!spot || lane.writing !== "done" || lane.forks.length === 0) return null;
          return (
            <path
              key={lane.lane.id}
              className="settle"
              d={`M${spot.write.patch + 14} ${spot.across}H${spot.test.leave - 4}`}
              stroke="var(--color-paper)"
              strokeWidth="2"
              strokeDasharray="0.1 5"
              strokeLinecap="round"
            />
          );
        })}
        {run.lanes.map((lane, i) => {
          const spot = plot.lanes[i];
          if (!spot || !lane.written) return null;
          const { leave, patch } = spot.write;
          const path = branchPath(trunk.across, leave, spot.across, patch);
          const done = lane.writing === "done" || lane.writing === "refused";
          const to = done ? patch : patch - 40;
          return (
            <g key={lane.lane.id}>
              <Line d={path.d} halo={path.clear} length={path.length} shown={path.until(to)} tone={lane.lane.tone} />
              {done && <Patch at={patch} across={spot.across} refused={lane.writing === "refused"} turned={upright} />}
              {lane.writing === "active" && <Head at={to} across={spot.across} tone={lane.lane.tone} />}
              {(lane.writing === "error" || lane.writing === "cancelled") && (
                <EndMark kind={lane.writing} at={to} across={spot.across} turned={upright} />
              )}
            </g>
          );
        })}
        {run.lanes.map((lane, i) => {
          const spot = plot.lanes[i];
          if (!spot || lane.forks.length === 0) return null;
          const { leave, ring } = spot.test;
          const path = branchPath(trunk.across, leave, spot.across, plot.end);
          const rings = lane.forks.map((fork, n) => {
            const bound = boundOf(fork.before);
            if (n === 0 || fork.before === 0) return ring;
            return bound < 0 ? (plot.marks[fork.before] ?? ring) - plot.pitch / 2 : ringAt(bound);
          });
          const head = headOf(lane, plot, ring, rings.at(-1) ?? ring, run.decided);
          // From the ring on, the line is drawn in pieces between the marks.
          const turn = branchPath(trunk.across, leave, spot.across, ring - 5);
          const pieces: Path[] = [
            turn,
            ...piecesOf(spot.across, ring + 5, plot.end, [...plot.marks, ...rings.filter((r) => r > ring)].sort((a, b) => a - b), 5),
          ];
          const halted = !lane.stop && (lane.testing === "error" || lane.testing === "cancelled");
          return (
            <g key={lane.lane.id}>
              <Line
                d={path.d}
                halo={path.clear}
                length={path.length}
                pieces={pieces}
                shown={path.until(head)}
                tone={lane.lane.tone}
              />
              <Marks run={lane} at={plot.marks} across={spot.across} pitch={plot.pitch} over={over} />
              {rings.map((at, n) => {
                return (
                  <circle
                    key={n}
                    className="settle"
                    cx={at}
                    cy={spot.across}
                    r="4.5"
                    fill="var(--color-ink)"
                    stroke="var(--color-paper)"
                    strokeWidth="2"
                  />
                );
              })}
              {halted && lane.testing !== "active" && lane.testing !== "ended" && lane.testing !== "none" && (
                <EndMark kind={lane.testing} at={head} across={spot.across} turned={upright} />
              )}
              {lane.testing === "active" && !lane.stop && (
                <Head at={head} across={spot.across} tone={lane.lane.tone} />
              )}
            </g>
          );
        })}
        {run.saved && (
          <>
            <path
              d={`M${trunk.from} ${trunk.across}H${trunk.to}`}
              className="draw"
              stroke="var(--color-paper)"
              strokeWidth="2"
              strokeDasharray={`${trunk.to - trunk.from} 4000`}
              strokeDashoffset={trunk.to - farthest}
              style={{ "--length": trunk.to - trunk.from } as React.CSSProperties}
            />
            <g className="settle">
              <path d="M1 1.5h42v42H1z" fill="var(--color-ink)" stroke="var(--color-paper)" strokeWidth="2" />
              <path d="M11 11.5h22v22H11z" fill="var(--color-paper)" />
            </g>
          </>
        )}
      </g>
    </svg>
  );
}
