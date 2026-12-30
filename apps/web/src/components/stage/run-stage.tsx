"use client";

import { useMemo, useRef } from "react";
import type { DemoReport } from "@/api/types";
import { useReplay } from "@/hooks/use-replay";
import { progressOf } from "@/lib/board";
import { formatElapsed, formatSeconds } from "@/lib/format";
import { headlineCase, ledgerOf } from "@/lib/outcomes";
import {
  type Chapter,
  chapters,
  framesOf,
  runSeconds,
  secondsInto,
  stopsOf,
} from "@/lib/replay";
import { modeWords } from "@/lib/words";
import { Shelf } from "../shelf";
import { Board } from "./board";
import { sceneOf } from "./scenes";

function Icon({ name }: { name: "play" | "pause" }) {
  return (
    <svg width="12" height="14" viewBox="0 0 12 14" fill="currentColor" aria-hidden="true">
      {name === "play" ? <path d="M0 0v14l12-7z" /> : <path d="M0 0h4v14H0zm8 0h4v14H8z" />}
    </svg>
  );
}

const items = (n: number) => `${n} ${n === 1 ? "item" : "items"}`;

function Result({ report }: { report: DemoReport }) {
  const { experiment: view, comparison } = report;
  const start = headlineCase(comparison.cases, comparison.results);
  const workload = comparison.cases.find((c) => c.case_id === start?.caseId);
  const result = comparison.results.find(
    (r) => r.candidate_id === "control" && r.case_id === start?.caseId && r.trial === start?.trial,
  );
  const ledger = result ? ledgerOf(result, workload) : null;
  const words = modeWords[view.spec.mode];
  const about = (
    <p className="max-w-[44ch] leading-relaxed">
      Forkcast takes the bug, forks one {words.saved} for every possible fix, and has a coding agent
      write each one. Then a separate evaluator runs the same tests on all of them.
    </p>
  );
  if (!ledger?.oversold || ledger.initial === null || ledger.sold === null)
    return (
      <div className="grid grid-cols-1 items-end gap-8 lg:grid-cols-[minmax(0,1fr)_22rem]">
        <h1 className="figure text-[clamp(2.75rem,7vw,5.5rem)]">
          {view.spec.issue?.title ?? view.spec.goal}
        </h1>
        {about}
      </div>
    );
  return (
    <>
      <div className="grid grid-cols-1 items-end gap-x-10 gap-y-5 lg:grid-cols-[minmax(0,1fr)_23rem]">
        <h1 className="figure text-[clamp(3.25rem,8vw,6rem)] leading-[0.95]">
          The shop had {items(ledger.initial)}.{" "}
          <span className="block text-fail">It sold {ledger.sold}.</span>
        </h1>
        {about}
      </div>
      <div className="mt-6">
        <div className="hidden sm:block">
          <Shelf initial={ledger.initial} sold={ledger.sold} columns={24} fill start={200} />
        </div>
        <div className="sm:hidden">
          <Shelf initial={ledger.initial} sold={ledger.sold} columns={7} fill start={200} />
        </div>
        <p className="mt-2 text-sm text-dim">
          The frame is the stock. Everything red was sold and did not exist.
        </p>
      </div>
    </>
  );
}

/** The result at a glance, the replay of how it came about, and the sheet of every test. */
export function RunStage({ report }: { report: DemoReport }) {
  const frames = useMemo(() => framesOf(report), [report]);
  const stops = useMemo(() => stopsOf(frames), [frames]);
  const player = useReplay(frames);
  const { experiment: view, comparison, events } = report;
  const frame = player.index === null ? null : (frames[player.index] ?? null);
  const seen = player.index === null ? null : events.slice(0, player.index + 1);
  const scene = frame
    ? sceneOf(report, frame.scene, progressOf(view, comparison, seen).results)
    : null;
  const total = runSeconds(events);
  const into = frame ? secondsInto(events, frame.event) : null;
  const present = new Set(frames.map((f) => f.scene.chapter));
  const names = (Object.keys(chapters) as Chapter[]).filter((c) => present.has(c));
  const now = frame ? names.indexOf(frame.scene.chapter) : -1;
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

  return (
    <section ref={stage} aria-label="The recorded run" className="scroll-mt-24 mx-auto max-w-[84rem] px-4 pt-6 sm:px-8 [overflow-anchor:none]">
      <div className="lg:min-h-[20.75rem]">
        {scene && frame ? (
          <>
            <h1 className="sr-only">Replay of the recorded run</h1>
            <div
              key={frame.scene.id}
              data-scene={frame.scene.kind}
              className="settle grid min-h-[33rem] grid-cols-1 content-start gap-x-14 gap-y-6 lg:min-h-[20.75rem] lg:grid-cols-[minmax(0,1fr)_minmax(0,1.08fr)] lg:content-center lg:items-center"
            >
              <div aria-live="polite">{scene.said}</div>
              <div className="min-w-0">{scene.shown}</div>
            </div>
          </>
        ) : (
          <Result report={report} />
        )}
      </div>

      <div className="mt-5 mb-6 flex flex-wrap items-center gap-x-3 gap-y-4" role="group" aria-label="Replay">
        <button
          type="button"
          className="button button-main min-w-[9.5rem]"
          onClick={toggle}
        >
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
            <button
              type="button"
              className="button"
              onClick={player.ended ? player.close : player.skip}
            >
              {player.ended ? "Close" : "Skip"}
            </button>
          </>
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
                    className={`min-h-11 w-full border-t-[3px] pt-1.5 text-left text-xs leading-tight whitespace-nowrap ${
                      i <= now ? "border-paper" : "border-rule text-dim"
                    } ${i === now ? "font-bold" : ""}`}
                  >
                    {chapters[chapter]}
                  </button>
                </li>
              ))}
            </ol>
            <p className="w-full text-sm lg:w-[11.5rem] lg:text-right">
              <strong>Replay.</strong>{" "}
              <span className="tabular-nums">
                {into === null
                  ? "Before the run"
                  : `${formatElapsed(into)} into the run`}
              </span>
            </p>
          </>
        ) : (
          <p className="max-w-[60ch] text-sm text-dim">
            {total !== null && `The run took ${formatSeconds(Math.round(total))}. `}
            The replay shows its recorded events in order, with the waiting cut out.
          </p>
        )}
      </div>

      <Board view={view} comparison={comparison} events={seen} />
    </section>
  );
}
