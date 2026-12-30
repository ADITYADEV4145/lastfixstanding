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
} from "@/api/types";

export const modeWords: Record<ExecutionMode, { name: string; detail: string }> = {
  sprites: {
    name: "Real Fly.io Sprites",
    detail: "Every timeline ran on its own Sprite, forked from one checkpoint.",
  },
  local: {
    name: "Local machine, no isolation",
    detail: "Real code and real measurements, in separate folders on one machine.",
  },
  fake: {
    name: "Test double",
    detail: "No real computer, agent or measurement was involved.",
  },
};

export const originWords: Record<CaseOrigin, { name: string; detail: string }> = {
  fixed: { name: "Planned", detail: "In the plan the owner approved." },
  memory: { name: "From memory", detail: "Added because a past experiment failed this way." },
  generated: {
    name: "Searched",
    detail: "Proposed during the run while looking for a counterexample. Exploratory.",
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
  charges_match_orders: "Every charge has one order",
  responses_truthful: "Buyers are told the truth",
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
  error: "Error",
  cancelled: "Cancelled",
};

export const metricWords: Record<MetricId, string> = {
  p50_latency_ms: "Typical response time (p50)",
  p95_latency_ms: "Slow response time (p95)",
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

const terminal = new Set<ExperimentState>(["completed", "inconclusive", "failed", "cancelled"]);
export const isTerminal = (state: ExperimentState) => terminal.has(state);

const count = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

export function describeScenario(p: ScenarioParams): string {
  const buyers = count(p.buyers, "buyer");
  const verb = p.buyers === 1 ? "asks" : "ask";
  const each = p.quantity > 1 ? ` ${p.quantity} each` : "";
  const arrival = {
    simultaneous: p.buyers === 1 ? "" : " at the same moment",
    staggered: ` one after another, ${p.stagger_ms} ms apart`,
    shuffled: " in a shuffled order",
  }[p.arrival];
  const stock =
    p.initial_stock === 0 ? "nothing is in stock" : `${p.initial_stock} in stock`;
  const parts = [
    `${buyers} ${verb} for${each || " one"}${arrival}, ${stock}.`,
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
