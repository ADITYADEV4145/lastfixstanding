import type {
  CandidateSummary,
  ComparisonView,
  Decision,
  ExperimentView,
  MetricId,
  MetricValue,
  Objective,
} from "@/api/types";
import { joinWords, timesEach } from "./format";
import { lanesOf } from "./lanes";
import { failuresOf, withNames } from "./names";
import { metricWords } from "./words";

export type OutcomeTone = "pass" | "hold" | "fail" | "none";

export interface Headline {
  tone: OutcomeTone;
  title: string;
  detail: string;
}

/** The decision in plain words, put together from the recorded results. */
export function explain(view: ExperimentView, comparison: ComparisonView | null): string {
  const { decision } = view;
  if (!decision) return "";
  if (!comparison) return withNames(decision.explanation, view, null);
  const lanes = lanesOf(view);
  const good = new Set([decision.recommended_candidate, ...(decision.tied_candidates ?? [])]);
  const passed = lanes.filter((l) => good.has(l.id));
  const lines: string[] = [];
  if (decision.outcome === "recommended")
    for (const { tag } of passed)
      lines.push(
        `Fix ${tag} passed all ${comparison.cases.length} tests, ${timesEach(view.spec.trials ?? 3)}.`,
      );
  if (decision.outcome === "tie")
    lines.push(
      `Fixes ${joinWords(passed.map((l) => l.tag))} passed all ${comparison.cases.length} tests. Their speed is too close to call.`,
    );
  if (decision.outcome === "no_winner") lines.push("No fix passed every test.");
  if (decision.outcome === "inconclusive")
    return withNames(decision.explanation, view, comparison);
  for (const lane of lanes.slice(1)) {
    const [first] = failuresOf(lane.id, comparison);
    if (first) lines.push(`Fix ${lane.tag} failed \u201c${first.name}\u201d: ${first.what}.`);
  }
  return lines.join(" ");
}

export function headlineOf(
  view: ExperimentView,
  comparison: ComparisonView | null = null,
): Headline | null {
  const { decision } = view;
  const title = (id: string) => lanesOf(view).find((l) => l.id === id)?.title ?? id;
  if (decision) {
    switch (decision.outcome) {
      case "recommended":
        return {
          tone: "pass",
          title: `Recommended: ${title(decision.recommended_candidate ?? "")}`,
          detail: explain(view, comparison),
        };
      case "tie":
        return {
          tone: "hold",
          title: `Tie: ${joinWords((decision.tied_candidates ?? []).map(title))}`,
          detail: explain(view, comparison),
        };
      case "no_winner":
        return { tone: "fail", title: "No winner", detail: explain(view, comparison) };
      case "inconclusive":
        return { tone: "hold", title: "Inconclusive", detail: explain(view, comparison) };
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

export function describeObjective(objective: Objective, trials = 3): string {
  const timed = objective.metric !== "patch_lines";
  if (timed && trials < 3)
    return `Each test ran ${trials === 1 ? "once" : "twice"}. That is too few to say which fix is faster, so speed does not count here.`;
  const goal = objective.direction === "minimize" ? "lowest" : "highest";
  const second = (objective.secondary ?? []).map((m) => metricWords[m].toLowerCase());
  const even = second.length
    ? `counts as even and is settled by ${joinWords(second)}`
    : "counts as a tie";
  return `Among fixes that pass every check, the ${goal} ${metricWords[
    objective.metric
  ].toLowerCase()} wins. A gap under ${objective.noise_floor_pct}% ${even}.`;
}
