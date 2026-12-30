import type { ComparisonView, ExperimentView, ForkcastEvent, Verdict } from "@/api/types";
import { boardOf, type LaneScore, type StageScore } from "@/lib/board";
import { plural } from "@/lib/format";
import { caseName, modeWords } from "@/lib/words";
import { ForkStem } from "../fork-stem";
import { LaneTag, toneColor, toneDash, VerdictGlyph } from "../glyphs";

function Segment({ score, on, stop }: { score: LaneScore; on: boolean; stop?: boolean }) {
  return (
    <div className="absolute inset-x-0 top-0 h-[3px]" aria-hidden="true">
      {on && (
        <svg width="100%" height="3" className="grow block overflow-visible">
          <line
            x1="0"
            x2="100%"
            y1="1.5"
            y2="1.5"
            stroke={toneColor[score.lane.tone]}
            strokeWidth="3"
            strokeDasharray={toneDash[score.lane.tone]}
          />
        </svg>
      )}
      {stop && (
        <span className="settle absolute top-1/2 right-0 -translate-y-1/2 bg-ink pl-1">
          <VerdictGlyph verdict="fail" size={20} />
        </span>
      )}
    </div>
  );
}

function Trial({ verdict }: { verdict: Verdict | null }) {
  if (verdict === "pass") return <span className="my-[3px] block h-[3px] bg-dim" />;
  if (verdict === "fail") return <span className="block h-[9px] bg-fail" />;
  if (verdict === null) return <span className="my-1 block h-px bg-edge/60" />;
  return <span className="block h-[9px] border border-hold" />;
}

function scoreWords({ ran, passed, stage }: StageScore): string {
  if (ran === 0) return "Not run";
  if (passed === ran) return ran === stage.cases.length ? `All ${ran} pass` : `${ran} pass`;
  return `${ran - passed} of ${ran} fail`;
}

function StageCell({ score, stage }: { score: LaneScore; stage: StageScore }) {
  return (
    <div className="relative pt-4 pr-4 lg:pt-3.5 lg:pr-6">
      <Segment score={score} on={stage.reached} stop={stage.stoppedHere} />
      <div
        className="grid max-w-[13.5rem] gap-x-[3px] sm:gap-x-1"
        style={{ gridTemplateColumns: `repeat(${stage.marks.length}, minmax(0, 1fr))` }}
        aria-hidden="true"
      >
        {stage.marks.map(({ workload, trials }) => (
          <span key={workload.case_id} title={caseName(workload)} className="grid gap-[2px]">
            {trials.map((verdict, i) => (
              <Trial key={i} verdict={verdict} />
            ))}
          </span>
        ))}
      </div>
      <p className={`mt-1.5 text-xs leading-tight sm:text-sm ${stage.failed ? "font-bold" : "text-dim"}`}>
        <span className="sr-only">{stage.stage.name}: </span>
        {scoreWords(stage)}
      </p>
    </div>
  );
}

function Outcome({ score, view, decided }: { score: LaneScore; view: ExperimentView; decided: boolean }) {
  const ran = score.stages.reduce((n, s) => n + s.ran, 0);
  const failed = score.stages.reduce((n, s) => n + s.failed, 0);
  const { decision } = view;
  if (score.lane.id === "control")
    return ran === 0 ? null : (
      <>
        <p className="figure text-2xl">Fails {plural(failed, "test")}</p>
        <p className="text-sm text-dim">The bug itself, measured</p>
      </>
    );
  const stop = score.stages.find((s) => s.stoppedHere);
  if (stop) {
    const mark = stop.marks.find((m) => m.trials.some((t) => t && t !== "pass"));
    const broke = mark?.trials.includes("fail");
    return (
      <div className="settle">
        <p className="figure text-2xl">{broke ? "Broke" : "Could not be tested"}</p>
        {mark && broke && <p className="text-sm">{caseName(mark.workload)}</p>}
      </div>
    );
  }
  if (!decided || !decision) return null;
  const recommended = decision.recommended_candidate === score.lane.id;
  const tied = (decision.tied_candidates ?? []).includes(score.lane.id);
  const summary = decision.candidates.find((c) => c.candidate_id === score.lane.id);
  if (!recommended && !tied && !summary?.qualified)
    return <p className="figure text-2xl">Not eligible</p>;
  return (
    <div className="settle">
      <p className="figure flex items-center gap-2 text-2xl">
        <VerdictGlyph verdict="pass" size={22} />
        {recommended ? "Recommended" : tied ? "Tied" : "Qualified"}
      </p>
      <p className="text-sm">
        Passed all {ran} tests, {view.spec.trials ?? 3} times each
      </p>
    </div>
  );
}

/** The whole run on one sheet: a row for each fork, a column for each test, a bar for each trial. */
export function Board({
  view,
  comparison,
  events = null,
}: {
  view: ExperimentView;
  comparison: ComparisonView;
  /** Everything up to the moment being replayed, or null for the finished run. */
  events?: ForkcastEvent[] | null;
}) {
  const { stages, lanes, progress } = boardOf(view, comparison, events);
  const total = stages.reduce((n, s) => n + s.cases.length, 0);
  const columns = {
    "--stages": stages.map((s) => `minmax(0, ${s.cases.length + 1}fr)`).join(" "),
    "--share": `minmax(0, ${(total + stages.length) * 1.75}rem)`,
  } as React.CSSProperties;
  const words = modeWords[view.spec.mode];
  return (
    <section aria-label="Every fork and every test" style={columns}>
      <div className="grid grid-cols-1 lg:grid-cols-[9.5rem_3.5rem_minmax(0,1fr)]">
        <div
          aria-hidden="true"
          className={`mb-2 hidden text-sm text-dim lg:col-start-3 lg:grid ${progress.planned ? "" : "invisible"} lg:grid-cols-[15.25rem_var(--share)_minmax(12rem,1fr)]`}
        >
          <span />
          <div className="grid" style={{ gridTemplateColumns: "var(--stages)" }}>
            {stages.map((s) => (
              <span key={s.id} className="pr-2">
                {s.name}
              </span>
            ))}
          </div>
        </div>
        <div className="mb-5 flex items-center lg:col-start-1 lg:row-start-2 lg:mb-0">
          {progress.saved && (
            <p className="settle w-full border-2 border-paper px-3 py-2 leading-snug font-bold">
              One {words.saved}
            </p>
          )}
        </div>
        <div className="hidden lg:col-start-2 lg:row-start-2 lg:block">
          <ForkStem lanes={lanes.filter((l) => l.forked).map((l) => l.lane)} count={lanes.length} />
        </div>
        <ol className="grid grid-cols-1 gap-y-6 lg:col-start-3 lg:row-start-2 lg:auto-rows-fr lg:gap-y-0">
          {lanes.map((score) => (
            <li
              key={score.lane.id}
              data-board={score.lane.id}
              className="grid grid-cols-1 lg:min-h-[4.875rem] lg:grid-cols-[15.25rem_var(--share)_minmax(12rem,1fr)]"
            >
              <div
                className={`relative flex items-start gap-3 pb-3 lg:pt-3 lg:pr-5 ${
                  score.lane.id === "control" ? (score.forked ? "" : "invisible") : progress.planned ? "" : "invisible"
                }`}
              >
                <div className="hidden lg:block">
                  <Segment score={score} on={score.forked} />
                </div>
                <LaneTag tag={score.lane.tag} tone={score.lane.tone} />
                <div className="min-w-0">
                  <p className="leading-snug font-bold">{score.lane.title}</p>
                  <p className="text-sm text-dim">
                    {score.lane.id === "control" || score.patched
                      ? score.lane.author
                      : score.forked
                        ? "No patch yet"
                        : "Proposed"}
                  </p>
                </div>
              </div>
              <div
                className={`grid ${score.forked ? "" : "invisible"}`}
                style={{ gridTemplateColumns: "var(--stages)" }}
              >
                {score.stages.map((stage) => (
                  <StageCell key={stage.stage.id} score={score} stage={stage} />
                ))}
              </div>
              <div className="relative pt-2 pb-3 lg:pt-2.5 lg:pb-1">
                <div className="hidden lg:block">
                  <Segment
                    score={score}
                    on={
                      score.stopped === null &&
                      score.stages.length > 0 &&
                      score.stages.every((s) => s.reached) &&
                      progress.decided
                    }
                  />
                </div>
                <Outcome score={score} view={view} decided={progress.decided} />
              </div>
            </li>
          ))}
        </ol>
      </div>
    </section>
  );
}
