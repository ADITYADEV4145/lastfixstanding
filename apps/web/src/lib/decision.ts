import type {
  CandidateSummary,
  Decision,
  ExperimentView,
  MetricId,
  MetricValue,
  Objective,
} from "@/api/types";
import { joinWords } from "./format";
import { metricWords } from "./words";

export type OutcomeTone = "pass" | "hold" | "fail" | "none";

export interface Headline {
  tone: OutcomeTone;
  title: string;
  detail: string;
}

export function headlineOf(view: ExperimentView): Headline | null {
  const { decision } = view;
  const title = (id: string) =>
    id === "control"
      ? "No fix"
      : (view.spec.hypotheses.find((h) => h.candidate_id === id)?.title ?? id);
  if (decision) {
    switch (decision.outcome) {
      case "recommended":
        return {
          tone: "pass",
          title: `Recommended: ${title(decision.recommended_candidate ?? "")}`,
          detail: decision.explanation,
        };
      case "tie":
        return {
          tone: "hold",
          title: `Tie: ${joinWords((decision.tied_candidates ?? []).map(title))}`,
          detail: decision.explanation,
        };
      case "no_winner":
        return { tone: "fail", title: "No winner", detail: decision.explanation };
      case "inconclusive":
        return { tone: "hold", title: "Inconclusive", detail: decision.explanation };
    }
  }
  if (view.state === "failed")
    return {
      tone: "fail",
      title: "The experiment failed",
      detail: view.error ?? "The server did not record a reason.",
    };
  if (view.state === "cancelled")
    return {
      tone: "none",
      title: "Cancelled",
      detail: "Results that arrived before the stop are kept below. There is no decision.",
    };
  if (view.state === "inconclusive")
    return {
      tone: "hold",
      title: "Inconclusive",
      detail: view.error ?? "The run ended without enough evidence for a decision.",
    };
  return null;
}

export const summariesOf = (decision: Decision): CandidateSummary[] => [
  decision.baseline,
  ...decision.candidates,
];

export const metricOf = (summary: CandidateSummary, metric: MetricId): MetricValue | null =>
  (summary.metrics ?? []).find((m) => m.metric === metric) ?? null;

export function metricsInOrder(objective: Objective, summaries: CandidateSummary[]): MetricId[] {
  const seen = new Set<MetricId>([objective.metric, ...(objective.secondary ?? [])]);
  for (const s of summaries) for (const m of s.metrics ?? []) seen.add(m.metric);
  return [...seen];
}

export function describeObjective(objective: Objective): string {
  const goal = objective.direction === "minimize" ? "lowest" : "highest";
  const second = (objective.secondary ?? []).map((m) => metricWords[m].toLowerCase());
  const even = second.length
    ? `counts as even and is settled by ${joinWords(second)}`
    : "counts as a tie";
  return `Among fixes that pass every check, the ${goal} ${metricWords[
    objective.metric
  ].toLowerCase()} wins. A gap under ${objective.noise_floor_pct}% ${even}.`;
}
