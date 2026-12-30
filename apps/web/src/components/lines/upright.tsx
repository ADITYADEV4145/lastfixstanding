"use client";

import type { ExperimentView } from "@/api/types";
import { useWidth } from "@/hooks/use-width";
import { untouched } from "@/lib/facts";
import { TALL, tallPlot } from "@/lib/plot";
import { type Run, tellLane } from "@/lib/run";
import { caseName, modeWords } from "@/lib/words";
import { LaneTag, VerdictGlyph } from "../glyphs";
import { Drawing } from "./drawing";
import { laneNote, patchSize, Pick, type Picking, TestAnchor, type TestLink } from "./parts";

const at = (left: number, top: number, more: React.CSSProperties = {}): React.CSSProperties => ({ left, top, right: 0, ...more });

/** The same drawing for a phone: it runs down the page, and each test is a row with its name. */
export function Upright({
  run,
  view,
  href,
  picking,
}: {
  run: Run;
  view: ExperimentView;
  href: TestLink;
  picking?: Picking;
}) {
  const [width, watch] = useWidth(358);
  const plot = tallPlot(run, width < 560 ? 30 : 40);
  const words = modeWords[view.spec.mode];
  const checkpoint = view.checkpoint?.checkpoint_id ?? view.spec.checkpoint_id;
  const kept = run.decided ? untouched(view) : null;
  const text = plot.text;
  return (
    <div data-lines="upright">
      <div ref={watch} className="relative" style={{ height: plot.along }}>
        <Drawing run={run} plot={plot} upright />
        <Pick id="saved" picking={picking} className="absolute" style={at(60, 0, { minHeight: 44 })}>
          <span className="block leading-5 font-bold">The {words.saved}</span>
          <span className="block font-mono text-note break-all text-dim">{run.saved ? checkpoint : "Not saved yet"}</span>
        </Pick>
        <ol>
          {run.lanes.slice(1).map((lane, i) => (
            <li key={lane.lane.id}>
              <Pick
                id={`write:${lane.lane.id}`}
                picking={picking}
                className="absolute flex flex-col justify-center py-1"
                style={at(text, plot.fixes[i] ?? 0, { height: TALL.fix - 4 })}
              >
                <span className="line-clamp-2 leading-5 font-bold">{lane.lane.title}</span>
                <span className="block text-note text-dim">
                  {laneNote(lane)}
                  {patchSize(lane) && (
                    <>
                      , <span className="whitespace-nowrap">{patchSize(lane)}</span>
                    </>
                  )}
                </span>
              </Pick>
              <p className="sr-only">{tellLane(lane, run.columns)}</p>
            </li>
          ))}
        </ol>
        {run.lanes.map((lane, i) => {
          const spot = plot.lanes[i];
          if (!spot) return null;
          const top = i === 0 ? spot.test.ring - 18 : spot.write.leave + 20;
          if (i === 0 && lane.forks.length === 0) return null;
          return (
            <span key={lane.lane.id} aria-hidden="true" className="absolute" style={{ left: spot.across - 12, top: i === 0 ? spot.test.ring + 10 : top - 12 }}>
              <LaneTag tag={lane.lane.tag} tone={lane.lane.tone} size="sm" />
            </span>
          );
        })}
        {run.stages.map((stage, i) => (
          <p key={stage.id} className="absolute flex items-end pb-2 text-note text-dim" style={at(text, plot.headings[i] ?? 0, { height: TALL.heading })}>
            {stage.name}
          </p>
        ))}
        {run.columns.map((column, i) => (
          <TestAnchor
            key={column.workload.case_id}
            run={run}
            column={column}
            index={i}
            href={href}
            className="absolute flex items-center hover:bg-paper/7"
            style={{ left: 40, right: 0, top: (plot.marks[i] ?? 0) - TALL.test / 2, height: TALL.test, paddingLeft: text - 40 }}
          >
            <span className="line-clamp-2 text-note">{caseName(column.workload)}</span>
          </TestAnchor>
        ))}
        {kept && (
          <p className="absolute text-note text-dim" style={at(text, plot.along - 24)}>
            The saved one never changed
          </p>
        )}
      </div>
      <ul className="mt-6 border-b border-rule">
        {run.lanes.map(({ lane, outcome }) =>
          outcome ? (
            <li key={lane.id} className="flex items-start gap-3 border-t border-rule py-3">
              <LaneTag tag={lane.tag} tone={lane.tone} />
              <div className="min-w-0">
                <p className={outcome.tone === "now" ? "leading-7 font-bold" : "figure flex items-center gap-2 text-head-s"}>
                  {outcome.title}
                  {outcome.tone === "pass" && <VerdictGlyph verdict="pass" size={20} />}
                </p>
                {outcome.detail && <p className="text-note text-dim">{outcome.detail}</p>}
              </div>
            </li>
          ) : null,
        )}
      </ul>
    </div>
  );
}
