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
    detail: "Real code and real measurements, in separate folders with no isolation between them.",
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
    detail: "Picked during the run to look for a break. Not in the approved plan.",
  },
  heldout: {
    name: "Held out",
    detail: "Written before any fix existed, never shown to a coding agent, and run last.",
  },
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

const count = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

export function describeScenario(p: ScenarioParams): string {
  const alone = p.buyers === 1;
  const arrival = {
    simultaneous: "at the same moment",
    staggered: `${p.stagger_ms} ms apart`,
    shuffled: "in a shuffled order",
  }[p.arrival];
  const wanted = count(p.quantity, "item");
  const stock =
    p.initial_stock === 0
      ? "Nothing is in stock."
      : `${p.initial_stock} ${p.initial_stock === 1 ? "is" : "are"} in stock.`;
  const parts = [
    alone
      ? `1 buyer asks for ${wanted}.`
      : `${p.buyers} buyers arrive ${arrival} and each ask for ${wanted}.`,
    stock,
  ];
  if (p.duplicates_per_request > 1) {
    const when = {
      none: "",
      concurrent: "all at once",
      sequential: "one after the other",
      after_timeout: "again after giving up on the first answer",
    }[p.duplicate_timing];
    parts.push(`Each request is sent ${p.duplicates_per_request} times, ${when}.`);
  }
  parts.push(
    p.server_workers === 1
      ? "The shop runs as one process."
      : `The shop runs as ${p.server_workers} separate processes.`,
  );
  if (p.auth_hold_for > 0)
    parts.push(
      `The payment step holds its answers until ${count(p.auth_hold_for, "request")} ${
        p.auth_hold_for === 1 ? "is" : "are"
      } waiting, so the overlap is deliberate.`,
    );
  if (p.auth_decline_first > 0)
    parts.push(`The first ${count(p.auth_decline_first, "payment")} will be declined.`);
  if (p.auth_error_first > 0)
    parts.push(`The first ${count(p.auth_error_first, "payment")} will fail with an error.`);
  if (p.restart_during_auth) parts.push("The shop is killed and restarted while a payment is open.");
  return parts.join(" ");
}
