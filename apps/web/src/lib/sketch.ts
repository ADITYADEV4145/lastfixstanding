import type { ExperimentView } from "@/api/types";
import { type Lane, lanesOf } from "./lanes";

export interface Sketch {
  lane: Lane;
  /** How far the writing of the fix got, from 0 to 1. */
  written: number;
  /** How far the fix got through the tests, from 0 to 1, or null when it was not tested. */
  tested: number | null;
  end: "broke" | "unsure" | "refused" | "cancelled" | "through" | "open";
}

/**
 * The shape of an experiment from what the list already holds. The place where a fix broke comes
 * from the first test that the decision names against it.
 */
export function sketchOf(view: ExperimentView): Sketch[] {
  const { decision } = view;
  const order = [...view.spec.initial_cases, ...(view.generated_cases ?? [])].map((c) => c.case_id);
  return lanesOf(view)
    .slice(1)
    .map((lane): Sketch => {
      const { patch, worker, evaluations } = lane;
      const refused = patch?.validation?.accepted === false;
      const written = patch ? 1 : worker?.sandbox_name ? 0.5 : 0;
      const base = { lane, written, tested: null };
      if (refused) return { ...base, end: "refused" };
      const summary = decision?.candidates.find((c) => c.candidate_id === lane.id);
      if (summary && patch) {
        const total = summary.cases_passed + summary.cases_failed + summary.cases_other;
        if (summary.qualified) return { ...base, tested: 1, end: "through" };
        if (summary.cases_failed) {
          const named = new Set((summary.rejection_reasons ?? []).map((r) => r.split(":")[0]));
          const first = order.findIndex((id) => named.has(id));
          return { ...base, tested: (first < 0 ? summary.cases_passed : first) / Math.max(1, total), end: "broke" };
        }
        return { ...base, tested: summary.cases_passed / Math.max(1, total), end: "unsure" };
      }
      if (view.state === "cancelled" || worker?.state === "cancelled") return { ...base, end: "cancelled" };
      if (worker?.state === "error" || evaluations.some((t) => t.state === "error"))
        return { ...base, tested: evaluations.length ? 0 : null, end: "unsure" };
      return { ...base, tested: evaluations.some((t) => t.sandbox_name) ? 0.05 : null, end: "open" };
    });
}

export const sketchWords: Record<Sketch["end"], string> = {
  broke: "broke on a test",
  unsure: "could not be tested",
  refused: "was refused",
  cancelled: "was cancelled",
  through: "passed everything",
  open: "has no result yet",
};
