import type { CaseResult, ComparisonView, Decision, WorkloadCase } from "@/api/types";

export type OutcomeKind = "confirmed" | "repeat" | "sold_out" | "declined" | "error" | "silent";

export interface Outcome {
  kind: OutcomeKind;
  label: string;
  count: number;
  codes: string[];
}

export const outcomeWords: Record<OutcomeKind, string> = {
  confirmed: "confirmed",
  repeat: "given the same order",
  sold_out: "sold out",
  declined: "payment declined",
  error: "error",
  silent: "no answer",
};

const order: OutcomeKind[] = ["confirmed", "repeat", "sold_out", "declined", "error", "silent"];

const byCode: Record<string, OutcomeKind> = {
  "200": "repeat",
  "201": "confirmed",
  "402": "declined",
  "409": "sold_out",
};

export function outcomeOf(code: string): OutcomeKind {
  const known = byCode[code];
  if (known) return known;
  if (/^\d{3}$/.test(code) && code !== "000") return "error";
  return "silent";
}

/** Requests the evaluator sent but did not count under any status are shown as unanswered. */
export function outcomesOf(result: CaseResult): Outcome[] {
  const found = new Map<OutcomeKind, Outcome>();
  const add = (kind: OutcomeKind, count: number, code?: string) => {
    if (count <= 0) return;
    const entry = found.get(kind) ?? { kind, label: outcomeWords[kind], count: 0, codes: [] };
    entry.count += count;
    if (code) entry.codes.push(code);
    found.set(kind, entry);
  };
  let counted = 0;
  for (const [code, count] of Object.entries(result.status_counts ?? {})) {
    counted += count;
    add(outcomeOf(code), count, code);
  }
  add("silent", result.requests_total - counted);
  return order.flatMap((kind) => found.get(kind) ?? []);
}

export interface Ledger {
  initial: number | null;
  sold: number | null;
  left: number | null;
  charges: number | null;
  orders: number | null;
  oversold: number;
  unaccounted: number | null;
}

/** Units come from the database the evaluator read, never from what the shop answered. */
export function ledgerOf(result: CaseResult, workload: WorkloadCase | undefined): Ledger {
  const initial = workload?.params.initial_stock ?? null;
  const orders = result.orders_committed ?? null;
  const quantity = workload?.params.quantity ?? null;
  const sold = orders === null || quantity === null ? null : orders * quantity;
  const left = result.final_stock ?? null;
  return {
    initial,
    sold,
    left,
    orders,
    charges: result.charges_captured ?? null,
    oversold: initial === null || sold === null ? 0 : Math.max(0, sold - initial),
    unaccounted: initial === null || sold === null || left === null ? null : initial - left - sold,
  };
}

export interface CaseVerdicts {
  workload: WorkloadCase;
  byCandidate: Map<string, CaseResult[]>;
}

export function groupByCase(cases: WorkloadCase[], results: CaseResult[]): CaseVerdicts[] {
  const rows = new Map<string, CaseVerdicts>(
    cases.map((c) => [c.case_id, { workload: c, byCandidate: new Map() }]),
  );
  for (const result of results) {
    const row = rows.get(result.case_id);
    if (!row) continue;
    const list = row.byCandidate.get(result.candidate_id) ?? [];
    list.push(result);
    list.sort((a, b) => a.trial - b.trial);
    row.byCandidate.set(result.candidate_id, list);
  }
  return [...rows.values()];
}

/** The case where the unpatched shop oversold the most, or simply the first one that ran. */
export function headlineCase(
  cases: WorkloadCase[],
  results: CaseResult[],
): { caseId: string; trial: number } | null {
  let best: { caseId: string; trial: number; score: number } | null = null;
  const byId = new Map(cases.map((c) => [c.case_id, c]));
  for (const result of results) {
    if (result.candidate_id !== "control") continue;
    const { oversold } = ledgerOf(result, byId.get(result.case_id));
    if (!best || oversold > best.score)
      best = { caseId: result.case_id, trial: result.trial, score: oversold };
  }
  if (best) return { caseId: best.caseId, trial: best.trial };
  const first = results[0];
  return first ? { caseId: first.case_id, trial: first.trial } : null;
}

/** The first counterexample the decision names, at a trial where it really broke a fix. */
export function brokenBy(
  decision: Decision | null | undefined,
  comparison: ComparisonView,
): { workload: WorkloadCase; trial: number } | null {
  for (const id of decision?.counterexample_case_ids ?? []) {
    const workload = comparison.cases.find((c) => c.case_id === id);
    const failure = comparison.results.find(
      (r) => r.case_id === id && r.candidate_id !== "control" && r.verdict === "fail",
    );
    if (workload && failure) return { workload, trial: failure.trial };
  }
  return null;
}
