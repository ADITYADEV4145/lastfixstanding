import type { CaseResult, ComparisonView, Decision, WorkloadCase } from "@/api/types";

export type OutcomeKind =
  | "confirmed"
  | "repeat"
  | "sold_out"
  | "declined"
  | "unavailable"
  | "error"
  | "gave_up"
  | "cut_off"
  | "silent";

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
  declined: "card declined",
  unavailable: "payment unavailable",
  error: "error",
  gave_up: "stopped waiting",
  cut_off: "cut off",
  silent: "no answer recorded",
};

const order = Object.keys(outcomeWords) as OutcomeKind[];

const byCode: Record<string, OutcomeKind> = {
  "200": "repeat",
  "201": "confirmed",
  "402": "declined",
  "409": "sold_out",
  "503": "unavailable",
  timeout: "gave_up",
  disconnected: "cut_off",
};

export function outcomeOf(code: string): OutcomeKind {
  const known = byCode[code];
  if (known) return known;
  if (/^\d{3}$/.test(code) && code !== "000") return "error";
  return "silent";
}

/** Requests the evaluator sent but did not count under any status are shown as unanswered. */
export function outcomesOf(result: Pick<CaseResult, "status_counts" | "requests_total">): Outcome[] {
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
  lost: number;
  extraOrders: number;
}

/** Units come from the database the evaluator read, never from what the shop answered. */
export function ledgerOf(
  result: Pick<CaseResult, "orders_committed" | "final_stock" | "charges_captured">,
  workload: WorkloadCase | undefined,
): Ledger {
  const initial = workload?.params.initial_stock ?? null;
  const orders = result.orders_committed ?? null;
  const quantity = workload?.params.quantity ?? null;
  const sold = orders === null || quantity === null ? null : orders * quantity;
  const left = result.final_stock ?? null;
  const buyers = workload?.params.buyers ?? null;
  return {
    initial,
    sold,
    left,
    orders,
    charges: result.charges_captured ?? null,
    oversold: initial === null || sold === null ? 0 : Math.max(0, sold - initial),
    lost: initial === null || sold === null || left === null ? 0 : Math.max(0, initial - left - sold),
    extraOrders: orders === null || buyers === null ? 0 : Math.max(0, orders - buyers),
  };
}

/** The one figure that says what happened to the stock, or null when it was not measured. */
export function figureOf(
  result: CaseResult,
  workload: WorkloadCase | undefined,
): { text: string; bad: boolean } | null {
  const { initial, sold, orders, oversold, lost, extraOrders } = ledgerOf(result, workload);
  if (initial === null || sold === null) return null;
  if (oversold) return { text: `Sold ${sold} of ${initial}`, bad: true };
  if (lost) return { text: `Lost ${lost} of ${initial}`, bad: true };
  if (extraOrders)
    return { text: `${orders} orders from ${workload?.params.buyers} buyers`, bad: true };
  return { text: `Sold ${sold} of ${initial}`, bad: false };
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

/** The case where the unpatched shop oversold the most for the stock it had, or the first one that ran. */
export function headlineCase(
  cases: WorkloadCase[],
  results: CaseResult[],
): { caseId: string; trial: number } | null {
  let best: { caseId: string; trial: number; score: number } | null = null;
  const byId = new Map(cases.map((c) => [c.case_id, c]));
  for (const result of results) {
    if (result.candidate_id !== "control") continue;
    const { sold, initial, oversold } = ledgerOf(result, byId.get(result.case_id));
    const score = oversold && sold && initial ? sold / initial : 0;
    if (!best || score > best.score) best = { caseId: result.case_id, trial: result.trial, score };
  }
  if (best) return { caseId: best.caseId, trial: best.trial };
  const first = results[0];
  return first ? { caseId: first.case_id, trial: first.trial } : null;
}

/** The first counterexample the decision names, at a trial where it really broke a fix. */
export function brokenBy(
  decision: Decision | null | undefined,
  comparison: ComparisonView,
): { workload: WorkloadCase; trial: number; candidateId: string } | null {
  for (const id of decision?.counterexample_case_ids ?? []) {
    const workload = comparison.cases.find((c) => c.case_id === id);
    const failure = comparison.results.find(
      (r) => r.case_id === id && r.candidate_id !== "control" && r.verdict === "fail",
    );
    if (workload && failure)
      return { workload, trial: failure.trial, candidateId: failure.candidate_id };
  }
  return null;
}
