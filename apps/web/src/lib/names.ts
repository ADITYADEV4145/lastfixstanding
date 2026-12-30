import type { ComparisonView, ExperimentView } from "@/api/types";
import { sentence } from "./format";
import { lanesOf } from "./lanes";
import { brokenWords, caseName, invariantWords, metricWords } from "./words";

const escaped = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

/** Puts names in place of the ids the evaluator writes. The words around them stay as recorded. */
export function withNames(
  text: string,
  view: ExperimentView,
  comparison: ComparisonView | null,
): string {
  const names = new Map<string, string>();
  for (const lane of lanesOf(view)) if (lane.id !== "control") names.set(lane.id, `fix ${lane.tag}`);
  for (const c of comparison?.cases ?? []) names.set(c.case_id, `\u201c${caseName(c)}\u201d`);
  for (const [id, word] of Object.entries(metricWords)) names.set(id, word.toLowerCase());
  for (const [id, word] of Object.entries(invariantWords)) names.set(id, `\u201c${word.toLowerCase()}\u201d`);
  const ids = [...names.keys()].sort((a, b) => b.length - a.length);
  const pattern = new RegExp(`(?<![\\w-])(?:${ids.map(escaped).join("|")})(?![\\w-])`, "g");
  const out = text.replace(pattern, (id) => names.get(id) ?? id);
  return sentence(out);
}

/** What a fix got wrong, case by case, read from the results themselves. */
export function failuresOf(
  candidateId: string,
  comparison: ComparisonView,
): { caseId: string; name: string; what: string; failed: number; ran: number }[] {
  return comparison.cases.flatMap((c) => {
    const mine = comparison.results.filter(
      (r) => r.case_id === c.case_id && r.candidate_id === candidateId,
    );
    const failed = mine.filter((r) => r.verdict === "fail");
    if (failed.length === 0) return [];
    const broken = new Set(
      failed.flatMap((r) => r.invariants.filter((i) => i.verdict === "fail").map((i) => i.invariant)),
    );
    // Overselling and going below zero are one mistake seen twice.
    if (broken.has("sales_within_stock")) broken.delete("stock_never_negative");
    const what = [...broken].map((i) => brokenWords[i]).join(", ") || "a check failed";
    return [{ caseId: c.case_id, name: caseName(c), what, failed: failed.length, ran: mine.length }];
  });
}
