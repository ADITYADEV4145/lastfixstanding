"use client";

import Link from "next/link";
import type { ExperimentView } from "@/api/types";
import { useWidth } from "@/hooks/use-width";
import { untouched } from "@/lib/facts";
import { widePlot } from "@/lib/plot";
import { shortName } from "@/lib/format";
import { countWords, type Run, tallyOf, tellLane } from "@/lib/run";
import { caseName, modeWords } from "@/lib/words";
import { LaneTag } from "../glyphs";
import { Drawing } from "./drawing";
import { laneNote, OutcomeWords, patchSize, type PatchLink, Pick, type Picking, TestAnchor, type TestLink } from "./parts";

const px = (left: number, top: number, width?: number): React.CSSProperties => ({ left, top, width });

/** The run as one drawing, from the saved computer on the left to the results on the right. */
export function Wide({
  run,
  view,
  href,
  patch,
  picking,
  low = false,
}: {
  run: Run;
  view: ExperimentView;
  href: TestLink;
  patch?: PatchLink;
  picking?: Picking;
  low?: boolean;
}) {
  const [width, watch] = useWidth(1280);
  const plot = widePlot(run, width, low);
  const words = modeWords[view.spec.mode];
  const { across: line } = plot.trunk;
  const checkpoint = view.checkpoint?.checkpoint_id ?? view.spec.checkpoint_id;
  const kept = run.decided ? untouched(view) : null;
  const bottom = plot.lanes.at(-1)?.across ?? 0;
  const first = plot.lanes.at(-1)?.test.leave ?? 0;
  return (
    <div ref={watch} className="relative" style={{ height: plot.across }} data-lines="wide">
      <Drawing run={run} plot={plot} />
      {run.saved && (
        <Pick id="saved" picking={picking} className="settle absolute z-10 pr-2" style={px(0, 52, 152)}>
          <p className="leading-5 font-bold">The {words.saved}</p>
          {checkpoint && <p className="mt-1 font-mono text-note whitespace-nowrap text-dim">{shortName(checkpoint, 18)}</p>}
        </Pick>
      )}
      {kept !== null && (
        <p className="settle absolute text-note text-dim" style={px(plot.outcome, line - 10)}>
          {kept ? "Never changed" : "It was changed"}
        </p>
      )}
      {run.planned &&
        run.stages.map((stage, i) => (
          <p key={stage.id} className="absolute text-note whitespace-nowrap text-dim" style={px((plot.bounds[i] ?? 0) + 2, line + 10)}>
            {stage.name}
          </p>
        ))}
      <ol>
        {run.lanes.map((lane, i) => {
          const { across, write, test } = plot.lanes[i] ?? { across: 0, write: { leave: 0, patch: 0 }, test: { leave: 0, ring: 0 } };
          const control = lane.lane.id === "control";
          const size = patchSize(lane);
          return (
            <li key={lane.lane.id} data-board={lane.lane.id} className={run.planned ? "" : "invisible"}>
              <Pick
                id={`write:${lane.lane.id}`}
                picking={picking}
                className="group absolute z-10 grid grid-cols-[1.75rem_minmax(0,1fr)] gap-x-2 text-left"
                style={px(plot.tag, across - 14, control || low ? first - plot.tag - 16 : write.patch - plot.tag - 20)}
              >
                <LaneTag tag={lane.lane.tag} tone={lane.lane.tone} />
                <span className={`block ${control ? "" : "mt-6"}`}>
                  <span className={`${low ? "line-clamp-1" : "line-clamp-2"} leading-5 font-bold`}>{lane.lane.title}</span>
                  <span className="block text-note text-dim">{laneNote(lane)}</span>
                </span>
              </Pick>
              {size && (
                <p
                  className="settle absolute -translate-x-1/2 text-note whitespace-nowrap text-dim tabular-nums"
                  style={px(write.patch, across - 32)}
                >
                  {patch ? (
                    <Link href={patch(lane.lane.id)} className="relative z-20 hover:text-paper hover:underline">
                      <span className="sr-only">Patch of fix {lane.lane.tag}, </span>
                      {size}
                    </Link>
                  ) : (
                    size
                  )}
                </p>
              )}
              {lane.forks.length > 0 && picking && (
                <Pick
                  id={`test:${lane.lane.id}`}
                  picking={picking}
                  label={`Clean ${lane.forks.length === 1 ? words.one : words.many} for ${control ? "no fix" : `fix ${lane.lane.tag}`}`}
                  className="absolute z-20 size-6 rounded-full"
                  style={px(test.ring - 12, across - 12)}
                />
              )}
              {run.stages.map((stage, s) => {
                const marks = lane.marks.slice(stage.from, stage.from + stage.count);
                const { ran, passed } = tallyOf(marks);
                if (ran === 0 && (!run.over || lane.reach + lane.forks.length === 0)) return null;
                return (
                  <p
                    key={stage.id}
                    className={`absolute text-note whitespace-nowrap ${passed === ran || lane.stop && stage.from > lane.stop.index ? "text-dim" : "font-bold"}`}
                    style={px((plot.bounds[s] ?? 0) + 2, across + 14)}
                  >
                    <span className="sr-only">{stage.name}: </span>
                    {countWords(marks)}
                  </p>
                );
              })}
              <div className="absolute" style={px(plot.outcome, across - 15, width - plot.outcome)}>
                <OutcomeWords outcome={lane.outcome} />
              </div>
              <p className="sr-only">{tellLane(lane, run.columns)}</p>
            </li>
          );
        })}
      </ol>
      {run.planned &&
        run.columns.map((column, i) => {
          const at = plot.marks[i] ?? 0;
          return (
            <TestAnchor
              key={column.workload.case_id}
              run={run}
              column={column}
              index={i}
              href={href}
              className="group absolute hover:bg-paper/7 focus-visible:z-20"
              style={{ ...px(at - plot.pitch / 2, line + 34, plot.pitch), height: bottom + 16 - line - 34 }}
            >
              <span
                className={`pointer-events-none absolute top-full z-30 mt-1 hidden border border-edge bg-raise px-3 py-1 text-note whitespace-nowrap group-hover:block group-focus-visible:block ${
                  at > width * 0.72 ? "right-0" : "left-0"
                }`}
              >
                {column.number}. {caseName(column.workload)}
              </span>
            </TestAnchor>
          );
        })}
    </div>
  );
}
