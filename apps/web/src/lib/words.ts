import type {
  CandidateState,
  Capability,
  CaseOrigin,
  ConnectionState,
  ExecutionMode,
  ExperimentState,
  InvariantId,
  MetricId,
  ScenarioParams,
  Verdict,
  WorkloadCase,
} from "@/api/types";
import { sentence } from "./format";

/** `one` and `many` name the thing a fork is. Only a Sprite may be called a Sprite. */
export const modeWords: Record<
  ExecutionMode,
  { name: string; place: string; detail: string; saved: string; one: string; many: string }
> = {
  sprites: {
    name: "Ran on Fly.io Sprites",
    place: "Fly.io Sprites",
    detail: "Every timeline ran on its own Sprite, forked from one checkpoint.",
    saved: "saved computer",
    one: "Sprite",
    many: "Sprites",
  },
  local: {
    name: "Ran in local copies on one machine",
    place: "Local copies on one machine",
    detail: "Real code and real measurements, in separate folders that are not isolated from each other.",
    saved: "saved copy",
    one: "local copy",
    many: "local copies",
  },
  fake: {
    name: "Test double, nothing really ran",
    place: "Test double",
    detail: "No real computer, agent or measurement was involved.",
    saved: "saved computer",
    one: "fork",
    many: "forks",
  },
};

export const originWords: Record<CaseOrigin, { name: string; detail: string }> = {
  fixed: { name: "Planned", detail: "In the plan the owner approved." },
  memory: { name: "From memory", detail: "Added because a past experiment failed this way." },
  generated: {
    name: "Searched",
    detail: "Chosen during the run, because no test so far had tried this combination.",
  },
  heldout: { name: "Held out", detail: "Written before any fix existed, and run last." },
};

export const verdictWords: Record<Verdict, string> = {
  pass: "Pass",
  fail: "Fail",
  unknown: "Unknown",
  unsupported: "Not supported",
  infra_error: "Could not run",
};

export const invariantWords: Record<InvariantId, string> = {
  stock_never_negative: "Stock never goes below zero",
  sales_within_stock: "Never sells more than it has",
  stock_reconciles: "Stock and orders add up",
  idempotent_requests: "One order per request",
  no_orphan_order: "Every order came from a buyer",
  charges_match_orders: "Every order has one charge",
  responses_truthful: "Buyers are told the truth",
};

export const brokenWords: Record<InvariantId, string> = {
  stock_never_negative: "stock went below zero",
  sales_within_stock: "it sold more than it had",
  stock_reconciles: "stock went missing",
  idempotent_requests: "one request became several orders",
  no_orphan_order: "an order came from nowhere",
  charges_match_orders: "charges and orders did not match",
  responses_truthful: "a buyer was told something untrue",
};

export const experimentStateWords: Record<ExperimentState, string> = {
  draft: "Writing the plan",
  approval_required: "Waiting for approval",
  approved: "Approved, not started",
  preparing: "Preparing the computer",
  checkpointed: "Computer saved",
  running: "Agents are writing fixes",
  evaluating: "Testing the fixes",
  deciding: "Comparing results",
  completed: "Finished",
  inconclusive: "Inconclusive",
  failed: "Failed",
  cancelled: "Cancelled",
};

export const timelineStateWords: Record<CandidateState, string> = {
  queued: "Waiting for a slot",
  provisioning: "Forking",
  implementing: "Writing the fix",
  patch_ready: "Patch ready",
  verifying: "Being tested",
  qualified: "Qualified",
  rejected: "Rejected",
  measured: "Measured",
  error: "Error",
  cancelled: "Cancelled",
};

export const metricWords: Record<MetricId, string> = {
  p50_latency_ms: "Median response time",
  p95_latency_ms: "p95 response time",
  throughput_rps: "Requests per second",
  patch_lines: "Lines changed",
};

export const connectionWords: Record<ConnectionState, string> = {
  not_configured: "Not set up",
  connected: "Connected, not tested",
  tested: "Working",
  restricted: "Restricted",
  failed: "Failing",
};

export const capabilityWords: Record<Capability["name"], { name: string; purpose: string }> = {
  sprites: { name: "Fly.io Sprites", purpose: "The computers that get forked" },
  github: { name: "GitHub", purpose: "Reads the issue" },
  model: { name: "Coding agent", purpose: "Writes the fixes" },
  box: { name: "Box", purpose: "Stores exported evidence" },
  pinecone: { name: "Pinecone", purpose: "Finds similar past failures" },
  deepgram: { name: "Deepgram", purpose: "Voice input" },
  workos: { name: "WorkOS", purpose: "Sign-in" },
};

/** The search names a case after everything in it. This is the short version, from the same facts. */
export function caseName(c: WorkloadCase): string {
  if (c.origin === "fixed" || c.origin === "heldout") return c.title;
  const p = c.params;
  const parts = [
    p.restart_during_auth && "crash during payment",
    (p.auth_error_first ?? 0) > 0 && "payment errors",
    (p.auth_decline_first ?? 0) > 0 && "declined cards",
    p.duplicate_timing === "after_timeout" && "impatient buyers",
    p.duplicate_timing === "concurrent" && "copies sent at once",
    p.duplicate_timing === "sequential" && "repeated requests",
    (p.quantity ?? 1) > 1 && `${p.quantity} items each`,
    (p.server_workers ?? 1) > 1 && `${p.server_workers} processes`,
  ].filter((x): x is string => Boolean(x));
  const name = parts.join(", ");
  return name ? sentence(name) : c.title;
}

const terminal = new Set<ExperimentState>(["completed", "inconclusive", "failed", "cancelled"]);
export const isTerminal = (state: ExperimentState) => terminal.has(state);

const units = [
  "no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven",
  "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen",
];
const tens = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"];

export function spell(n: number): string {
  if (!Number.isInteger(n) || n < 0 || n > 99) return String(n);
  if (n < 20) return units[n] ?? String(n);
  const rest = n % 10;
  return `${tens[Math.floor(n / 10)]}${rest ? `-${units[rest]}` : ""}`;
}

/** What happens in a test, told once. The bare numbers are in `scenarioFacts`. */
export function describeScenario(p: ScenarioParams): string {
  const { buyers, quantity, initial_stock: stock, duplicates_per_request: copies } = p;
  const alone = buyers === 1;
  const wanted =
    stock === 1 && quantity === 1
      ? "the last item"
      : alone
        ? `${spell(quantity)} ${quantity === 1 ? "item" : "items"}`
        : `${spell(quantity)} ${quantity === 1 ? "item" : "items"} each`;
  const arrival = {
    simultaneous: "at the same moment",
    staggered: `one after another, ${p.stagger_ms} ms apart`,
    shuffled: `at random moments within ${p.stagger_ms} ms`,
  }[p.arrival];
  const parts = [
    `${sentence(spell(buyers))} ${alone ? "buyer asks" : "buyers ask"} for ${wanted}${alone ? "" : ` ${arrival}`}.`,
  ];
  const each = alone ? "The buyer" : "Each";
  if (copies > 1)
    parts.push(
      {
        none: `${each} sends the request ${spell(copies)} times.`,
        concurrent: `${each} sends the same request ${spell(copies)} times at once.`,
        sequential: `${each} sends the same request ${spell(copies)} times in a row.`,
        after_timeout:
          copies === 2
            ? `${each} gives up on the first answer and asks again.`
            : `${each} gives up on the answer and asks again, ${spell(copies)} times in all.`,
      }[p.duplicate_timing],
    );
  if (p.auth_hold_for > 1)
    parts.push(
      `Payment waits until ${p.auth_hold_for === buyers * copies ? `all ${p.auth_hold_for}` : p.auth_hold_for} are in line, so the collision is planned, not luck.`,
    );
  const first = (n: number, ends: string) =>
    n === 1 ? `The first payment ${ends}.` : `The first ${spell(n)} payments ${ends.replace("is ", "are ").replace("fails", "fail")}.`;
  if (p.auth_decline_first > 0) parts.push(first(p.auth_decline_first, "is declined"));
  if (p.auth_error_first > 0) parts.push(first(p.auth_error_first, "fails with an error"));
  if (p.restart_during_auth)
    parts.push("While a payment is open, the shop is killed and started again.");
  return parts.join(" ");
}

export const scenarioFacts = (p: ScenarioParams): string =>
  [
    `${p.buyers} ${p.buyers === 1 ? "buyer" : "buyers"}`,
    p.initial_stock === 0 ? "nothing in stock" : `${p.initial_stock} in stock`,
    `${p.server_workers} ${p.server_workers === 1 ? "process" : "processes"}`,
  ].join(", ");
