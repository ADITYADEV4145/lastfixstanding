"use client";

import Link from "next/link";
import { useMemo, useRef } from "react";
import type { DemoReport } from "@/api/types";
import { useReplay } from "@/hooks/use-replay";
import { NAME } from "@/lib/brand";
import { formatElapsed, formatSeconds, plural } from "@/lib/format";
import { headlineCase, ledgerOf } from "@/lib/outcomes";
import {
  type Chapter,
  chapters,
  chapterTimes,
  framesOf,
  runSeconds,
  secondsInto,
  stopsOf,
} from "@/lib/replay";
import { runOf } from "@/lib/run";
import { patchHref, recordHref } from "@/lib/tabs";
import { modeWords } from "@/lib/words";
import { LaneTag } from "../glyphs";
import { Board } from "../lines/board";
import { Strip } from "../lines/rows";
import { Shelf } from "../shelf";
import { sceneOf } from "./scenes";

function Icon({ name }: { name: "play" | "pause" }) {
  return (
    <svg width="12" height="14" viewBox="0 0 12 14" fill="currentColor" aria-hidden="true">
      {name === "play" ? <path d="M0 0v14l12-7z" /> : <path d="M0 0h4v14H0zm8 0h4v14H8z" />}
    </svg>
  );
}

const testHref = (caseId: string) => recordHref("/evidence", { tab: "replay", case: caseId });

/** How many the unfixed shop sold of how few, or null when it did not oversell. */
function oversaleOf({ comparison }: DemoReport): { caseId: string; initial: number; sold: number } | null {
  const start = headlineCase(comparison.cases, comparison.results);
  const workload = comparison.cases.find((c) => c.case_id === start?.caseId);
  const result = comparison.results.find(
    (r) => r.candidate_id === "control" && r.case_id === start?.caseId && r.trial === start?.trial,
  );
  const ledger = result ? ledgerOf(result, workload) : null;
  return start && ledger?.oversold && ledger.initial !== null && ledger.sold !== null
    ? { caseId: start.caseId, initial: ledger.initial, sold: ledger.sold }
    : null;
}

function Result({ report }: { report: DemoReport }) {
  const { experiment: view } = report;
  const oversale = oversaleOf(report);
  const about = (
    <p className="max-w-[44ch]">
      {NAME} takes the bug, forks one {modeWords[view.spec.mode].saved} for every possible fix, and
      has a coding agent write each one. Then a separate evaluator runs the same tests on all of
      them.
    </p>
  );
  if (!oversale)
    return (
      <div className="grid grid-cols-1 items-end gap-x-10 gap-y-4 lg:grid-cols-[minmax(0,1fr)_23rem]">
        <h1 className="figure text-[clamp(2.75rem,7vw,5rem)] leading-[0.98]">
          {view.spec.issue?.title ?? view.spec.goal}
        </h1>
        {about}
      </div>
    );
  return (
    <>
      <div className="grid grid-cols-1 items-end gap-x-10 gap-y-4 lg:grid-cols-[minmax(0,1fr)_23rem]">
        <h1 className="hero figure">
          The shop had {plural(oversale.initial, "item")}.{" "}
          <span className="block text-fail">It sold {oversale.sold}.</span>
        </h1>
        {about}
      </div>
      <div className="mt-6 low:mt-4">
        <div className="hidden sm:block low:hidden">
          <Shelf initial={oversale.initial} sold={oversale.sold} columns={24} fill start={200} />
        </div>
        <div className="hidden low:block">
          <Shelf initial={oversale.initial} sold={oversale.sold} columns={24} fill start={200} zoom={2.3} />
        </div>
        <div className="sm:hidden">
          <Shelf initial={oversale.initial} sold={oversale.sold} columns={7} fill start={200} />
        </div>
      </div>
    </>
  );
}

/** The result at a glance, the replay of how it came about, and the drawing of every test. */
export function RunStage({ report }: { report: DemoReport }) {
  const frames = useMemo(() => framesOf(report), [report]);
  const stops = useMemo(() => stopsOf(frames), [frames]);
  const times = useMemo(() => chapterTimes(frames), [frames]);
  const player = useReplay(frames);
  const { experiment: view, comparison, events } = report;
  const frame = player.index === null ? null : (frames[player.index] ?? null);
  const run = useMemo(
    () => runOf(view, comparison, events, player.index === null ? null : player.index + 1),
    [view, comparison, events, player.index],
  );
  const scene = frame ? sceneOf(report, frame.scene, run) : null;
  const total = runSeconds(events);
  const into = frame ? secondsInto(events, frame.event) : null;
  const present = new Set(frames.map((f) => f.scene.chapter));
  const names = (Object.keys(chapters) as Chapter[]).filter((c) => present.has(c));
  const now = frame ? names.indexOf(frame.scene.chapter) : -1;
  const time = player.index === null ? null : times[player.index];
  const filled = (i: number) => {
    if (i !== now) return i < now ? 1 : 0;
    if (player.still || !time?.total) return 1;
    return (time.before + (frame?.hold ?? 0)) / time.total;
  };
  const stage = useRef<HTMLElement>(null);
  const toggle = () => {
    if (player.playing) return player.pause();
    // On a phone the picture sits above the button, so bring its top into view first.
    if (player.index === null && window.innerWidth < 1024)
      stage.current?.scrollIntoView({ block: "start" });
    player.play();
  };
  const open = (chapter: Chapter) => {
    const first = frames.findIndex((f) => f.scene.chapter === chapter);
    player.jump(stops.find((s) => s >= first) ?? first);
  };
  const oversale = oversaleOf(report);
  const clock = into === null ? "Before the run" : `${formatElapsed(into)} into the run`;

  return (
    <section
      ref={stage}
      aria-label="The recorded run"
      className="page scroll-mt-20 pt-4 [overflow-anchor:none] lg:pt-6 low:pt-3"
    >
      <div className="lg:min-h-[19.5rem] low:min-h-[15rem]">
        {scene && frame ? (
          <>
            <h1 className="sr-only">Replay of the recorded run</h1>
            <div
              key={frame.scene.id}
              data-scene={frame.scene.kind}
              className="settle grid min-h-[31rem] grid-cols-1 content-start items-start gap-x-14 gap-y-4 lg:min-h-0 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.08fr)]"
            >
              <div aria-live="polite">{scene.said}</div>
              <div className="min-w-0 lg:pt-1">{scene.shown}</div>
            </div>
          </>
        ) : (
          <Result report={report} />
        )}
      </div>

      <div
        className="mt-4 mb-4 flex flex-wrap items-center gap-x-3 gap-y-3 lg:mt-4 lg:mb-6 low:my-3"
        role="group"
        aria-label="Replay"
      >
        <button type="button" className="button button-main min-w-[7.75rem] sm:min-w-[9.5rem]" onClick={toggle}>
          <Icon name={player.playing ? "pause" : "play"} />
          {player.playing
            ? "Pause"
            : player.ended
              ? "Play again"
              : player.index === null
                ? "Play the run"
                : "Continue"}
        </button>
        {frame && (
          <>
            <button type="button" className="button" onClick={() => player.step(1)} disabled={player.ended}>
              Step
            </button>
            <button type="button" className="button" onClick={player.ended ? player.close : player.skip}>
              {player.ended ? "Close" : "Skip"}
            </button>
          </>
        )}
        {!frame && (
          <a href="#break" className="button sm:hidden">
            Break it yourself
          </a>
        )}
        {frame ? (
          <>
            <ol className="hidden min-w-0 flex-1 gap-1 pl-3 lg:flex">
              {names.map((chapter, i) => (
                <li key={chapter} className="flex-1">
                  <button
                    type="button"
                    onClick={() => open(chapter)}
                    aria-current={i === now ? "step" : undefined}
                    className={`relative min-h-11 w-full pt-2 text-left text-note whitespace-nowrap ${
                      i <= now ? "" : "text-dim"
                    } ${i === now ? "font-bold" : ""}`}
                  >
                    <span aria-hidden="true" className="absolute inset-x-0 top-0 h-[3px] bg-rule">
                      <span
                        className="block h-full origin-left bg-paper"
                        style={{
                          transform: `scaleX(${filled(i)})`,
                          transition:
                            i === now && player.playing && !player.still
                              ? `transform ${frame.hold}ms linear`
                              : undefined,
                        }}
                      />
                    </span>
                    {chapters[chapter]}
                  </button>
                </li>
              ))}
            </ol>
            <p className="ml-auto text-note tabular-nums lg:ml-0 lg:w-[8rem] lg:text-right">
              <span className="hidden lg:inline">{clock}</span>
              <span className="lg:hidden">
                {formatElapsed(into ?? 0)}
                <span className="sr-only">{into === null ? ", before the run" : " into the run"}</span>
              </span>
            </p>
          </>
        ) : (
          <div className="text-note text-dim lg:flex lg:flex-1 lg:justify-between lg:gap-8">
            <p>
              {total !== null && `The run took ${formatSeconds(Math.round(total))}. `}
              The replay cuts out the waiting.
            </p>
            {oversale && (
              <p>
                The frame is the stock. Everything red was sold and did not exist.{" "}
                <Link href={testHref(oversale.caseId)} className="link">
                  See this test
                </Link>
              </p>
            )}
          </div>
        )}
      </div>

      {frame && (
        <ul aria-hidden="true" className="mb-6 lg:hidden">
          {run.lanes.map((lane) => (
            <li key={lane.lane.id} className="flex h-7 items-center gap-3">
              <LaneTag tag={lane.lane.tag} tone={lane.lane.tone} size="sm" />
              <Strip run={run} lane={lane} width={314} height={24} size={14} />
            </li>
          ))}
        </ul>
      )}

      <Board run={run} view={view} href={testHref} patch={(fix) => patchHref("/evidence", fix)} />
    </section>
  );
}
