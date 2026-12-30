import type { CaseResult, ExecutionMode, InvariantId, Verdict, WorkloadCase } from "@/api/types";
import { joinWords } from "./format";
import { ledgerOf } from "./outcomes";
import { brokenWords } from "./words";

/** One line of the measured file: a recorded result without what is the same for all of them. */
export type GridTrial = Pick<
  CaseResult,
  | "case_id"
  | "candidate_id"
  | "trial"
  | "seed"
  | "verdict"
  | "requests_total"
  | "status_counts"
  | "orders_committed"
  | "final_stock"
  | "charges_captured"
  | "duration_ms"
  | "infrastructure_error"
> & { problems: { invariant: InvariantId; verdict: Verdict; observed: string }[] };

export interface GridFix {
  fix_id: string;
  title: string;
  sha256: string | null;
  lines_added: number;
  lines_removed: number;
  source_tree_sha256: string;
  patch: string;
}

type Repeat = "none" | "concurrent" | "after_timeout";

/** Written by `python -m lastfix.grid measure`. Nothing in it is edited afterwards. */
export interface Grid {
  evaluator_version: string;
  fixture_digest: string;
  source_commit: string;
  mode: ExecutionMode;
  machine: string;
  started_at: string;
  finished_at: string;
  trials: number;
  options: {
    buyers: number[];
    orders: { quantity: number; initial_stock: number }[];
    repeats: Repeat[];
    crash: boolean[];
    processes: number[];
  };
  fixes: GridFix[];
  cases: WorkloadCase[];
  workload_digests: Record<string, string[]>;
  left_out: { case_id: string; reason: string }[];
  results: GridTrial[];
}

export interface Choice {
  buyers: number;
  quantity: number;
  repeat: Repeat;
  crash: boolean;
  processes: number;
}

export const caseOf = (grid: Grid, choice: Choice): WorkloadCase | null =>
  grid.cases.find(
    ({ params: p }) =>
      p.buyers === choice.buyers &&
      p.quantity === choice.quantity &&
      p.duplicate_timing === choice.repeat &&
      p.restart_during_auth === choice.crash &&
      p.server_workers === choice.processes,
  ) ?? null;

export const trialsOf = (grid: Grid, choice: Choice, fixId: string): GridTrial[] => {
  const id = caseOf(grid, choice)?.case_id;
  return grid.results.filter((r) => r.case_id === id && r.candidate_id === fixId);
};

export type Fate = "survived" | "broke" | "unmeasured";

/** One failed trial is enough to break a fix. Surviving takes every trial. */
export function fateOf(trials: GridTrial[], wanted: number): Fate {
  if (trials.some((t) => t.verdict === "fail")) return "broke";
  return trials.length === wanted && trials.every((t) => t.verdict === "pass") ? "survived" : "unmeasured";
}

/** The trial to draw: the first one that broke, or else the first. */
export const shownTrial = (trials: GridTrial[]): GridTrial | null =>
  trials.find((t) => t.verdict === "fail") ?? trials[0] ?? null;

export function brokenRules(trials: GridTrial[]): string {
  const broken = new Set(
    trials.flatMap((t) => t.problems.filter((p) => p.verdict === "fail").map((p) => p.invariant)),
  );
  // Overselling and going below zero are one mistake seen twice.
  if (broken.has("sales_within_stock")) broken.delete("stock_never_negative");
  return joinWords([...broken].map((id) => brokenWords[id]));
}

/** The figure beside the picture. A shop can sell the right number and still charge the wrong one. */
export function headlineFigure(trial: GridTrial, workload: WorkloadCase): string | null {
  const { initial, sold, orders, charges, oversold, lost, extraOrders } = ledgerOf(trial, workload);
  if (initial === null || sold === null) return null;
  if (oversold) return `Sold ${sold} of ${initial}`;
  if (lost) return `Lost ${lost} of ${initial}`;
  if (extraOrders) return `${orders} orders, ${workload.params.buyers === 1 ? "1 buyer" : `${workload.params.buyers} buyers`}`;
  if (charges !== null && charges !== orders) return `Sold ${sold}, charged ${charges}`;
  return `Sold ${sold} of ${initial}`;
}

export const RUSH: Choice = { buyers: 15, quantity: 1, repeat: "none", crash: false, processes: 1 };

interface Dare {
  name: string;
  breaks: string[];
  choice: Choice;
}

const wanted: Dare[] = [
  { name: "Crash it", breaks: ["take-then-pay"], choice: { ...RUSH, crash: true } },
  { name: "Break the lock", breaks: ["one-till"], choice: { ...RUSH, processes: 2 } },
  { name: "Break the refund", breaks: ["pay-then-refund"], choice: { ...RUSH, repeat: "concurrent" } },
  {
    name: "All at once",
    breaks: ["take-then-pay", "one-till", "pay-then-refund"],
    choice: { ...RUSH, repeat: "concurrent", crash: true, processes: 2 },
  },
];

/** The shortcuts whose promise the measurements keep: each fix named survived the rush and breaks here. */
export const daresOf = (grid: Grid): Dare[] =>
  wanted.filter(({ breaks, choice }) =>
    grid.fixes.slice(1).every(({ fix_id: id }) => {
      const here = fateOf(trialsOf(grid, choice, id), grid.trials);
      return breaks.includes(id)
        ? here === "broke" && fateOf(trialsOf(grid, RUSH, id), grid.trials) === "survived"
        : here === "survived";
    }),
  );

export const replayCommand = (caseId: string, fixId: string) =>
  `uv run python -m lastfix.grid replay ${caseId} ${fixId}`;
