"use client";

import Link from "next/link";
import { useWidth } from "@/hooks/use-width";
import { piecesOf, spreadColumns } from "@/lib/plot";
import { countWords, type LaneRun, type Mark, type Run, type Stage } from "@/lib/run";
import { LaneTag } from "../glyphs";
import { Line, Marks } from "./lane";
import { laneNote, OutcomeWords, type PatchLink, patchSize, type TestLink } from "./parts";

/** One lane on its own: the line and its tests, without the fork it came from. */
export function Strip({
  run,
  lane,
  width,
  height = 28,
  size,
  still,
}: {
  run: Run;
  lane: LaneRun;
  width: number;
  height?: number;
  size?: number;
  still?: boolean;
}) {
  const pitch = pitchOf(run, width);
  const { marks, end } = spreadColumns(run.columns, 0, pitch, GAP);
  const across = Math.floor(height / 2) + 0.5;
  const { stop, reach } = lane;
  const to =
    lane.forks.length === 0 && reach === 0
      ? 0
      : stop
        ? (marks[stop.index] ?? 0) - pitch / 2 + 1
        : reach === marks.length && run.decided
          ? end
          : reach
            ? (marks[reach - 1] ?? 0) + pitch / 2
            : 6;
  return (
    <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} fill="none" aria-hidden="true" className="block">
      <Line
        d={`M0 ${across}H${end}`}
        length={end}
        pieces={piecesOf(across, 0, end, marks, size && size < 15 ? 3 : 5)}
        shown={to}
        tone={lane.lane.tone}
        still={still && to === end}
      />
      <Marks run={lane} at={marks} across={across} pitch={pitch} size={size} over={run.over} />
    </svg>
  );
}

/** The test that explains a count: the first one that failed, or else the first. */
const telling = (run: Run, stage: Stage, marks: Mark[]) => {
  const failed = marks.findIndex((m) => m.worst && m.worst !== "pass");
  return run.columns[stage.from + Math.max(0, failed)]?.workload.case_id ?? "";
};

const GAP = 8;
const pitchOf = (run: Run, width: number) =>
  Math.min(28, (width - GAP * Math.max(0, run.stages.length - 1)) / Math.max(1, run.columns.length));

/** A row for each fork, for pages too narrow for the drawing. */
export function Rows({ run, href, patch }: { run: Run; href: TestLink; patch: PatchLink }) {
  const [width, watch] = useWidth(326);
  const beside = width >= 600;
  const strip = Math.max(120, beside ? width - 180 - 172 - 40 : width);
  const { bounds } = spreadColumns(run.columns, 0, pitchOf(run, strip), GAP);
  const row = beside ? "grid grid-cols-[11.25rem_minmax(0,1fr)_10.75rem] items-start gap-x-5" : "";
  return (
    <div ref={watch} data-lines="rows">
      {run.planned && (
        <div aria-hidden="true" className={`pb-1 ${row}`}>
          {beside && <span />}
          <p className="relative h-5 text-note text-dim">
            {run.stages.map((stage, i) => (
              <span key={stage.id} className="absolute top-0 whitespace-nowrap" style={{ left: bounds[i] }}>
                {{ planned: "Planned", search: "Search", heldout: "Held-out" }[stage.id]}
              </span>
            ))}
          </p>
        </div>
      )}
      <ol className="border-b border-rule">
        {run.lanes.map((lane) => (
          <li key={lane.lane.id} data-board={lane.lane.id} className={`border-t border-rule py-3 ${row}`}>
            <div className="flex items-start gap-3">
              <LaneTag tag={lane.lane.tag} tone={lane.lane.tone} />
              <div className="min-w-0 flex-1">
                <p className="leading-5 font-bold">{lane.lane.title}</p>
                <p className="text-note text-dim">
                  {laneNote(lane)}
                  {patchSize(lane) && (
                    <>
                      ,{" "}
                      <Link
                        href={patch(lane.lane.id)}
                        className="link whitespace-nowrap tabular-nums"
                      >
                        <span className="sr-only">Patch of fix {lane.lane.tag}, </span>
                        {patchSize(lane)}
                      </Link>
                    </>
                  )}
                </p>
              </div>
              {!beside && (
                <div className="max-w-[50%] text-right">
                  <OutcomeWords outcome={lane.outcome} className="[&_.figure]:justify-end" />
                </div>
              )}
            </div>
            <div className={beside ? "" : "mt-2"}>
              <Strip run={run} lane={lane} width={strip} />
              <p className="relative mt-1 h-5 text-note text-dim">
                {run.stages.map((stage, i) => {
                  const marks = lane.marks.slice(stage.from, stage.from + stage.count);
                  if (!run.over && marks.every((m) => !m.worst)) return null;
                  return (
                    <span key={stage.id} className="absolute top-0 whitespace-nowrap" style={{ left: bounds[i] }}>
                      <span className="sr-only">{stage.name}: </span>
                      <Link href={href(telling(run, stage, marks))} className="link">
                        {countWords(marks)}
                      </Link>
                    </span>
                  );
                })}
              </p>
            </div>
            {beside && <OutcomeWords outcome={lane.outcome} />}
          </li>
        ))}
      </ol>
    </div>
  );
}
