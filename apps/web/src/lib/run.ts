import type {
  CandidateState,
  CaseResult,
  ComparisonView,
  ExperimentView,
  ForkcastEvent,
  Timeline,
  Verdict,
  WorkloadCase,
} from "@/api/types";
import { sentence, timesEach } from "./format";
import { type Lane, lanesOf } from "./lanes";
import { caseName, isTerminal } from "./words";

export type StageId = "planned" | "search" | "heldout";

/** One test, in the order in which the run got to it. */
export interface Column {
  workload: WorkloadCase;
  stage: StageId;
  number: number;
}

export interface Stage {
  id: StageId;
  name: string;
  from: number;
  count: number;
}

const stageOf: Record<WorkloadCase["origin"], StageId> = {
  fixed: "planned",
  memory: "search",
  generated: "search",
  heldout: "heldout",
};
const stageNames: Record<StageId, string> = {
  planned: "Planned tests",
  search: "Search",
  heldout: "Held-out tests",
};
const stageOrder = Object.keys(stageNames) as StageId[];

const isResult = (e: ForkcastEvent) => e.type === "evaluation.case.completed";

export function columnsOf(cases: WorkloadCase[], events: ForkcastEvent[]): Column[] {
  const first = new Map<unknown, number>();
  for (const e of events)
    if (isResult(e) && !first.has(e.data?.case_id)) first.set(e.data?.case_id, e.seq);
  const rank = (c: WorkloadCase, i: number) => first.get(c.case_id) ?? 1e9 + i;
  return cases
    .map((workload, i) => ({ workload, stage: stageOf[workload.origin], rank: rank(workload, i) }))
    .sort((a, b) => stageOrder.indexOf(a.stage) - stageOrder.indexOf(b.stage) || a.rank - b.rank)
    .map(({ workload, stage }, i) => ({ workload, stage, number: i + 1 }));
}

export const stagesOf = (columns: Column[]): Stage[] =>
  stageOrder.flatMap((id) => {
    const from = columns.findIndex((c) => c.stage === id);
    const count = columns.filter((c) => c.stage === id).length;
    return count ? [{ id, name: stageNames[id], from, count }] : [];
  });

export interface Fork {
  name: string;
  /** The test it was made for, as a position in the columns. */
  before: number;
}

export interface Mark {
  trials: (Verdict | null)[];
  /** The worst that any trial said so far, or null when none has run. */
  worst: Verdict | null;
  /** It ran after the fix had already broken. */
  late: boolean;
}

export type Writing = "none" | "waiting" | "forking" | "active" | "done" | "refused" | "error" | "cancelled";

export interface Outcome {
  /** A result, the best result, or only what is going on right now. */
  tone: "pass" | "plain" | "now";
  title: string;
  detail: string;
}

export interface LaneRun {
  lane: Lane;
  /** The fork in which the fix was written, once the log names it. */
  written: string | null;
  writing: Writing;
  patched: boolean;
  /** Clean forks for testing, in the order they were made. */
  forks: Fork[];
  marks: Mark[];
  /** How many tests the line has passed. */
  reach: number;
  stop: { index: number; kind: "fail" | "unsure" } | null;
  testing: "none" | "active" | "ended" | "error" | "cancelled";
  outcome: Outcome | null;
}

export interface Run {
  columns: Column[];
  stages: Stage[];
  lanes: LaneRun[];
  /** What had been recorded at this moment. */
  planned: boolean;
  saved: boolean;
  decided: boolean;
  /** Nothing more will come. */
  over: boolean;
  results: CaseResult[];
}

const severity: Verdict[] = ["fail", "infra_error", "unknown", "unsupported", "pass"];
export const worstOf = (verdicts: (Verdict | null)[]) =>
  severity.find((v) => verdicts.includes(v)) ?? null;

export const tallyOf = (marks: Mark[]) => ({
  ran: marks.filter((m) => m.worst).length,
  passed: marks.filter((m) => m.worst === "pass").length,
  failed: marks.filter((m) => m.worst === "fail").length,
  unsure: marks.filter((m) => m.worst && m.worst !== "pass" && m.worst !== "fail").length,
});

/** What a group of tests came to, in the few words that fit under it. */
export function countWords(marks: Mark[]): string {
  const { ran, passed, failed, unsure } = tallyOf(marks);
  if (ran === 0) return "Not run";
  if (failed && unsure) return `${failed} failed, ${unsure} could not run`;
  if (failed) return `${failed} of ${ran} ${failed === 1 ? "fails" : "fail"}`;
  if (unsure) return `${unsure} could not run`;
  if (passed < marks.length) return `${passed} ${passed === 1 ? "passes" : "pass"}`;
  return passed === 1 ? "Passes" : `All ${passed} pass`;
}

/**
 * The state of every timeline after the first `seen` events, or everything recorded when `seen` is
 * null. It holds what the events and results say and nothing that would have to be guessed.
 */
export function runOf(
  view: ExperimentView,
  comparison: ComparisonView | null,
  events: ForkcastEvent[],
  seen: number | null = null,
): Run {
  const whole = seen === null;
  const shown = whole ? events : events.slice(0, seen);
  const has = (type: ForkcastEvent["type"], id?: string) =>
    shown.some((e) => e.type === type && (id === undefined || e.candidate_id === id));
  const columns = columnsOf(comparison?.cases ?? view.spec.initial_cases, events);
  const groups = stagesOf(columns);
  const indexOf = new Map(columns.map((c, i) => [c.workload.case_id, i]));
  const arrived = new Set(shown.filter(isResult).map((e) => e.data?.result_id));
  const all = comparison?.results ?? [];
  const results = whole ? all : all.filter((r) => arrived.has(r.result_id));
  const decided = whole ? Boolean(view.decision) : has("decision.ready");
  const over = whole ? isTerminal(view.state) : decided;
  const trials = view.spec.trials ?? 3;

  const stateOf = (timeline: Timeline | null | undefined): CandidateState | null => {
    if (!timeline) return null;
    if (whole) return timeline.state ?? "queued";
    const last = shown.findLast(
      (e) => e.type === "timeline.state" && e.timeline_id === timeline.timeline_id,
    );
    return (last?.data?.state as CandidateState | undefined) ?? null;
  };
  const forksOf = (lane: Lane, roles: string[]) => {
    const made = shown
      .filter((e) => e.type === "sprite.forked" && e.candidate_id === lane.id && roles.includes(String(e.data?.role)))
      .map((e) => {
        const own = events.filter((r) => isResult(r) && r.candidate_id === lane.id);
        const at = (r: ForkcastEvent) => indexOf.get(String(r.data?.case_id)) ?? -1;
        const next = own.find((r) => r.seq > e.seq);
        const index = next ? at(next) : -1;
        // Lanes may take the tests of a group in another order, so a fork made for the group
        // stands before all of it.
        const group = groups.find((s) => index >= s.from && index < s.from + s.count);
        const begun = group && own.some((r) => r.seq < e.seq && at(r) >= group.from && at(r) < group.from + group.count);
        return { name: String(e.data?.sandbox_name ?? ""), before: group && !begun ? group.from : index };
      });
    const known = [lane.worker, ...lane.evaluations].filter((t) => t && roles.includes(t.role));
    // Without its events, a page still knows the last fork of each timeline.
    if (whole)
      for (const t of known)
        if (t?.sandbox_name && !made.some((f) => f.name === t.sandbox_name))
          made.push({ name: t.sandbox_name, before: made.length ? -1 : 0 });
    return made;
  };

  const lanes = lanesOf(view).map((lane): LaneRun => {
    const control = lane.id === "control";
    const mine = results.filter((r) => r.candidate_id === lane.id);
    let stop: LaneRun["stop"] = null;
    const marks = columns.map(({ workload }, index): Mark => {
      const own = mine.filter((r) => r.case_id === workload.case_id);
      const verdicts = Array.from(
        { length: Math.max(trials, own.length) },
        (_, i) => own.find((r) => r.trial === i + 1)?.verdict ?? null,
      );
      const worst = worstOf(verdicts);
      const late = stop !== null;
      if (!control && !stop && worst && worst !== "pass")
        stop = { index, kind: worst === "fail" ? "fail" : "unsure" };
      return { trials: verdicts, worst, late };
    });
    const ended = stop as LaneRun["stop"];
    const last = marks.findLastIndex((m) => m.worst !== null);
    const reach = ended ? ended.index : last + 1;

    const written = control ? null : (forksOf(lane, ["candidate"]).at(-1)?.name ?? null);
    const forks = forksOf(lane, ["control", "evaluation"]).map((f) => ({
      ...f,
      before: f.before < 0 ? Math.min(last + 1, columns.length) : f.before,
    }));
    const patched = whole ? lane.patch !== null : has("patch.ready", lane.id) || has("patch.rejected", lane.id);
    const refused = patched && lane.patch?.validation?.accepted === false;

    const maker = control ? null : stateOf(lane.worker);
    const writing: Writing = control
      ? "none"
      : refused
        ? "refused"
        : patched
          ? "done"
          : maker === "error" || maker === "rejected"
            ? "error"
            : maker === "cancelled" || (whole && view.state === "cancelled" && written)
              ? "cancelled"
              : written
                ? "active"
                : maker === "provisioning"
                  ? "forking"
                  : maker === "queued" && !over
                    ? "waiting"
                    : "none";

    const tester = stateOf(control ? lane.worker : lane.evaluations.at(-1));
    const finished = marks.length > 0 && marks.every((m) => m.trials.every((t) => t !== null));
    const testing: LaneRun["testing"] =
      forks.length === 0 && mine.length === 0
        ? tester === "error" && control
          ? "error"
          : "none"
        : tester === "error" && !ended
          ? "error"
          : tester === "cancelled" && !finished
            ? "cancelled"
            : over || finished || tester === "measured" || tester === "rejected" || tester === "qualified"
              ? "ended"
              : "active";
    const partial = { lane, written, writing, patched, forks, marks, reach, stop: ended, testing };
    return { ...partial, outcome: outcomeOf(partial, columns, view, decided, over) };
  });

  return {
    columns,
    stages: groups,
    lanes,
    planned: whole ? view.spec.hypotheses.length > 0 : has("plan.ready"),
    saved: whole
      ? Boolean(view.checkpoint ?? view.spec.checkpoint_id)
      : has("checkpoint.created") || has("template.ready"),
    decided,
    over,
    results,
  };
}

function outcomeOf(
  run: Omit<LaneRun, "outcome">,
  columns: Column[],
  view: ExperimentView,
  decided: boolean,
  over: boolean,
): Outcome | null {
  const { lane, marks, stop, writing, testing } = run;
  const { ran, failed, unsure } = tallyOf(marks);
  const plain = (title: string, detail = ""): Outcome => ({ tone: "plain", title, detail });
  const now = (title: string, detail = ""): Outcome => ({ tone: "now", title, detail });
  const { decision } = view;
  // An error that ended the whole run is told once, above the drawing.
  const error = lane.evaluations.at(-1)?.error ?? lane.worker?.error ?? "";
  const trouble = error === view.error ? "" : sentence(error);

  if (lane.id === "control") {
    if (failed) return plain(`Fails ${failed} of ${ran}`, "The bug, before any fix");
    if (unsure) return plain("Could not be measured", `${unsure} could not run`);
    if (testing === "error") return plain("Stopped by an error", trouble);
    if (testing === "cancelled") return plain("Cancelled", ran ? `After ${ran} tests` : "Before any test");
    if (testing === "active") return now("Being tested", `${ran} of ${columns.length} so far`);
    return ran ? plain(`Passes all ${ran}`, "The bug did not show") : null;
  }
  if (stop?.kind === "fail") {
    const column = columns[stop.index];
    return plain(`Broke on test ${column?.number}`, column ? caseName(column.workload) : "");
  }
  if (writing === "refused")
    return plain("Refused", (lane.patch?.validation?.reasons ?? [])[0] ?? "Its patch was not allowed");
  if (stop) return plain("Could not be tested", `${unsure} could not run`);
  if (decided && decision) {
    const summary = decision.candidates.find((c) => c.candidate_id === lane.id);
    const recommended = decision.recommended_candidate === lane.id;
    const tied = (decision.tied_candidates ?? []).includes(lane.id);
    if (recommended || tied || summary?.qualified) {
      return {
        tone: "pass",
        title: recommended ? "Recommended" : tied ? "Tied" : "Qualified",
        detail: `Passed all ${ran}, ${timesEach(view.spec.trials ?? 3)}`,
      };
    }
  }
  if (writing === "error" || testing === "error")
    return plain(writing === "error" && !run.written ? "No fork was made" : "Stopped by an error", trouble);
  if (writing === "cancelled" || testing === "cancelled")
    return plain("Cancelled", ran ? `After ${ran} ${ran === 1 ? "test" : "tests"}` : "Before any test");
  if (decided) return plain("Out", ran ? `${ran} of ${columns.length} tests ran` : "It was not tested");
  if (testing === "active") return now("Being tested", `${ran} of ${columns.length} so far`);
  if (over) return null;
  if (testing === "ended") return now(`Passed all ${ran}`, "No decision yet");
  if (writing === "done") return now("Ready to test");
  if (writing === "active") return now("Being written");
  if (writing === "forking") return now("Being forked");
  return writing === "waiting" ? now("Waiting for a slot") : null;
}

/** The whole story of one timeline in sentences, for people who do not see the drawing. */
export function tellLane(run: LaneRun, columns: Column[]): string {
  const { lane, written, forks, marks, stop, patched } = run;
  const say: string[] = [];
  if (written) say.push(`Written in ${written}.`);
  if (patched && lane.patch)
    say.push(`Its patch adds ${lane.patch.lines_added} lines and removes ${lane.patch.lines_removed}.`);
  if (forks.length)
    say.push(`Tested in ${forks.length === 1 ? "one clean fork" : `${forks.length} clean forks`}: ${forks.map((f) => f.name).join(", ")}.`);
  const { ran, passed, failed, unsure } = tallyOf(marks);
  if (ran)
    say.push(
      `Of ${ran} tests ${passed} passed${failed ? `, ${failed} failed` : ""}${unsure ? `, ${unsure} could not run` : ""}.`,
    );
  if (stop) say.push(`The line stops at test ${columns[stop.index]?.number}.`);
  return say.join(" ") || "Nothing has been recorded for it yet.";
}
