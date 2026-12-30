import type {
  CaseResult,
  ComparisonView,
  ExperimentView,
  ForkcastEvent,
  Verdict,
  WorkloadCase,
} from "@/api/types";
import { type Lane, lanesOf } from "./lanes";

export type StageId = "planned" | "search" | "heldout";

export interface Stage {
  id: StageId;
  name: string;
  cases: WorkloadCase[];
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

export const stagesOf = (comparison: ComparisonView): Stage[] =>
  (["planned", "search", "heldout"] as const)
    .map((id) => ({
      id,
      name: stageNames[id],
      cases: comparison.cases.filter((c) => stageOf[c.origin] === id),
    }))
    .filter((s) => s.cases.length > 0);

/** How far a run had got after some event. Without events it is the whole recording. */
export interface Progress {
  planned: boolean;
  saved: boolean;
  forked: (candidateId: string) => boolean;
  patched: (candidateId: string) => boolean;
  results: CaseResult[];
  decided: boolean;
}

export function progressOf(
  view: ExperimentView,
  comparison: ComparisonView,
  events: ForkcastEvent[] | null,
): Progress {
  if (!events)
    return {
      planned: true,
      saved: Boolean(view.checkpoint ?? view.spec.checkpoint_id),
      forked: (id) => (view.timelines ?? []).some((t) => t.candidate_id === id && t.sandbox_name),
      patched: (id) => (view.patches ?? []).some((p) => p.candidate_id === id),
      results: comparison.results,
      decided: Boolean(view.decision),
    };
  const has = (type: ForkcastEvent["type"], id?: string) =>
    events.some((e) => e.type === type && (id === undefined || e.candidate_id === id));
  const seen = new Set(
    events.filter((e) => e.type === "evaluation.case.completed").map((e) => e.data?.result_id),
  );
  return {
    planned: has("plan.ready"),
    saved: has("checkpoint.created") || has("template.ready"),
    forked: (id) => has("sprite.forked", id),
    patched: (id) => has("patch.ready", id),
    results: comparison.results.filter((r) => seen.has(r.result_id)),
    decided: has("decision.ready"),
  };
}

export interface StageScore {
  stage: Stage;
  marks: { workload: WorkloadCase; trials: (Verdict | null)[] }[];
  passed: number;
  ran: number;
  failed: number;
  /** The timeline reached this stage and carried on past it. */
  reached: boolean;
  stoppedHere: boolean;
}

export interface LaneScore {
  lane: Lane;
  forked: boolean;
  patched: boolean;
  stages: StageScore[];
  stopped: StageId | null;
}

export function scoreLane(
  lane: Lane,
  stages: Stage[],
  progress: Progress,
  trials: number,
): LaneScore {
  const mine = progress.results.filter((r) => r.candidate_id === lane.id);
  let stopped: StageId | null = null;
  const scored = stages.map((stage): StageScore => {
    const marks = stage.cases.map((workload) => {
      const own = mine.filter((r) => r.case_id === workload.case_id);
      return {
        workload,
        trials: Array.from(
          { length: Math.max(trials, own.length) },
          (_, i) => own.find((r) => r.trial === i + 1)?.verdict ?? null,
        ),
      };
    });
    const done = marks.filter((m) => m.trials.some((t) => t !== null));
    const failed = done.filter((m) => m.trials.some((t) => t !== null && t !== "pass")).length;
    const before = stopped;
    const stoppedHere = before === null && lane.id !== "control" && failed > 0;
    if (stoppedHere) stopped = stage.id;
    return {
      stage,
      marks,
      ran: done.length,
      failed,
      passed: done.length - failed,
      reached: done.length > 0 && before === null,
      stoppedHere,
    };
  });
  return {
    lane,
    forked: progress.forked(lane.id),
    patched: progress.patched(lane.id),
    stages: scored,
    stopped,
  };
}

export function boardOf(
  view: ExperimentView,
  comparison: ComparisonView,
  events: ForkcastEvent[] | null,
): { stages: Stage[]; lanes: LaneScore[]; progress: Progress } {
  const stages = stagesOf(comparison);
  const progress = progressOf(view, comparison, events);
  return {
    stages,
    progress,
    lanes: lanesOf(view).map((lane) => scoreLane(lane, stages, progress, view.spec.trials ?? 3)),
  };
}
