import type { CaseOrigin, InvariantId, ScenarioParams, WorkloadCase } from "../src/api/types.ts";

export const invariants: InvariantId[] = [
  "stock_never_negative",
  "sales_within_stock",
  "stock_reconciles",
  "idempotent_requests",
  "no_orphan_order",
  "charges_match_orders",
  "responses_truthful",
];

function workload(
  case_id: string,
  title: string,
  origin: CaseOrigin,
  params: Partial<ScenarioParams>,
  rationale: string,
  extra: Partial<WorkloadCase> = {},
): WorkloadCase {
  return {
    case_id,
    title,
    origin,
    params: {
      buyers: 20,
      initial_stock: 1,
      quantity: 1,
      duplicates_per_request: 1,
      duplicate_timing: "none",
      server_workers: 1,
      arrival: "simultaneous",
      stagger_ms: 0,
      auth_latency_ms: 20,
      auth_hold_for: 0,
      auth_decline_first: 0,
      auth_error_first: 0,
      restart_during_auth: false,
      ...params,
    },
    seeds: [101, 211, 307],
    invariants,
    latency_eligible: false,
    rationale,
    source_failure_id: null,
    ...extra,
  };
}

// The titles and shapes are the ones the evaluator uses, so long titles and odd counts get tested.
export const cases = {
  flash: workload(
    "flash-sale",
    "Twenty buyers, one item, one process",
    "fixed",
    { auth_hold_for: 20 },
    "The reported bug. Replies are held until every buyer who got past the stock check is waiting, so the interleaving does not depend on luck.",
  ),
  flashTwo: workload(
    "flash-sale-two-workers",
    "Twenty buyers, one item, two processes",
    "fixed",
    { auth_hold_for: 20, server_workers: 2 },
    "The same race where memory is not shared between the processes serving it.",
  ),
  steady: workload(
    "steady-sale",
    "Forty buyers over a fifth of a second, twenty items",
    "fixed",
    { buyers: 40, initial_stock: 20, arrival: "shuffled", stagger_ms: 200 },
    "No hold and no fault, so its response times are comparable between candidates.",
    { latency_eligible: true },
  ),
  double: workload(
    "double-click",
    "Three buyers send three copies at once",
    "fixed",
    {
      buyers: 3,
      initial_stock: 9,
      duplicates_per_request: 3,
      duplicate_timing: "concurrent",
      auth_hold_for: 9,
    },
    "Copies of one request overlap and there is enough stock to fill all of them.",
  ),
  retry: workload(
    "retry-after-timeout",
    "Two buyers give up waiting and ask again",
    "fixed",
    {
      buyers: 2,
      initial_stock: 4,
      duplicates_per_request: 2,
      duplicate_timing: "after_timeout",
      auth_latency_ms: 300,
    },
    "The client stops waiting while the first attempt is still being authorised.",
  ),
  declined: workload(
    "declined-then-next-buyer",
    "The first card is declined, the next buyer wants the same item",
    "fixed",
    { buyers: 2, arrival: "staggered", stagger_ms: 150, auth_decline_first: 1 },
    "A refused purchase must leave the item for sale.",
  ),
  outage: workload(
    "authoriser-outage",
    "The authoriser fails once, the next buyer wants the same item",
    "fixed",
    { buyers: 2, arrival: "staggered", stagger_ms: 150, auth_error_first: 1 },
    "No decision means no order, no charge and no lost stock.",
  ),
  crash: workload(
    "probe-d0e92d3f",
    "Multi-unit purchases, stock that leaves a remainder, a crash during authorisation and more demand than stock",
    "generated",
    { buyers: 3, initial_stock: 5, quantity: 2, auth_hold_for: 3, restart_during_auth: true },
    "No case so far includes multi-unit purchases, stock that leaves a remainder and a crash during authorisation. It adds 9 untried combinations.",
  ),
  crashTwo: workload(
    "probe-5cf8575a",
    "Several worker processes, a crash during authorisation, a slow authoriser and arrivals spread over time",
    "generated",
    {
      buyers: 3,
      initial_stock: 3,
      server_workers: 2,
      arrival: "staggered",
      stagger_ms: 15,
      auth_latency_ms: 120,
      restart_during_auth: true,
    },
    "No case so far combines several worker processes with a crash during authorisation. It adds 6 untried combinations.",
  ),
  memory: workload(
    "memory-1f0c77aa",
    "Seen before: clients that give up and retry, more demand than stock and several worker processes",
    "memory",
    {
      buyers: 3,
      initial_stock: 2,
      duplicates_per_request: 2,
      duplicate_timing: "after_timeout",
      server_workers: 2,
      auth_latency_ms: 260,
    },
    "An earlier verified failure broke idempotent_requests here (structured match, score 0.82).",
    { source_failure_id: "fail_sample0000000001" },
  ),
  heldCrowd: workload(
    "heldout-crowd-three-workers",
    "Thirty-five buyers, two left, three workers",
    "heldout",
    {
      buyers: 35,
      initial_stock: 2,
      server_workers: 3,
      arrival: "shuffled",
      stagger_ms: 60,
      auth_latency_ms: 35,
      auth_hold_for: 9,
    },
    "Confirms the overselling result with a different crowd, stock level and worker count.",
  ),
  heldCrash: workload(
    "heldout-crash-with-spare-stock",
    "The service dies during authorisation with two workers and two left",
    "heldout",
    {
      buyers: 6,
      initial_stock: 2,
      server_workers: 2,
      auth_latency_ms: 30,
      auth_hold_for: 4,
      restart_during_auth: true,
    },
    "Recovery with more than one unfinished purchase and more than one process.",
  ),
  heldMixed: workload(
    "heldout-mixed-refusals",
    "Multi-unit purchases with an outage and two declines",
    "heldout",
    {
      buyers: 7,
      initial_stock: 7,
      quantity: 3,
      arrival: "staggered",
      stagger_ms: 40,
      auth_latency_ms: 55,
      auth_decline_first: 2,
      auth_error_first: 1,
    },
    "Every refused purchase must give back exactly what it took.",
  ),
};

export interface Ran {
  counts: Record<string, number>;
  orders: number;
  stock: number;
  charges: number;
  repeated?: number;
}

const ran = (counts: Record<string, number>, orders: number, stock: number, more: Partial<Ran> = {}): Ran => ({
  counts,
  orders,
  stock,
  charges: orders,
  ...more,
});

const correct: Record<string, Ran> = {
  "flash-sale": ran({ "201": 1, "409": 19 }, 1, 0),
  "flash-sale-two-workers": ran({ "201": 1, "409": 19 }, 1, 0),
  "steady-sale": ran({ "201": 20, "409": 20 }, 20, 0),
  "double-click": ran({ "200": 6, "201": 3 }, 3, 6),
  "retry-after-timeout": ran({ "200": 2, timeout: 2 }, 2, 2),
  "declined-then-next-buyer": ran({ "201": 1, "402": 1 }, 1, 0),
  "authoriser-outage": ran({ "201": 1, "503": 1 }, 1, 0),
  "probe-d0e92d3f": ran({ "201": 2, "409": 1, disconnected: 2 }, 2, 1),
  "probe-5cf8575a": ran({ "201": 3, disconnected: 3 }, 3, 0),
  "memory-1f0c77aa": ran({ "200": 2, "409": 2, timeout: 2 }, 2, 0),
  "heldout-crowd-three-workers": ran({ "201": 2, "409": 33 }, 2, 0),
  "heldout-crash-with-spare-stock": ran({ "201": 2, "409": 4, disconnected: 2 }, 2, 0),
  "heldout-mixed-refusals": ran({ "201": 2, "402": 2, "409": 2, "503": 1 }, 2, 1),
};

export const behaviours = {
  correct,
  nearly: correct,
  race: {
    ...correct,
    "flash-sale": ran({ "201": 20 }, 20, -19),
    "flash-sale-two-workers": ran({ "201": 20 }, 20, -19),
    "steady-sale": ran({ "201": 40 }, 40, -20),
    "double-click": ran({ "201": 9 }, 9, 0, { charges: 3, repeated: 3 }),
    "retry-after-timeout": ran({ "201": 2, timeout: 2 }, 4, 0, { charges: 2, repeated: 2 }),
    "probe-d0e92d3f": ran({ "201": 3, disconnected: 3 }, 3, -1),
    "memory-1f0c77aa": ran({ "201": 3, timeout: 3 }, 6, -4, { charges: 3, repeated: 3 }),
    "heldout-crowd-three-workers": ran({ "201": 21, "409": 14 }, 21, -19),
    "heldout-crash-with-spare-stock": ran({ "201": 6, disconnected: 6 }, 6, -4),
    "heldout-mixed-refusals": ran({ "201": 3, "402": 2, "409": 1, "503": 1 }, 3, -2),
  },
  strands: {
    ...correct,
    "probe-d0e92d3f": ran({ "409": 3, disconnected: 2 }, 0, 1),
    "probe-5cf8575a": ran({ "409": 3, disconnected: 3 }, 0, 0),
    "heldout-crash-with-spare-stock": ran({ "409": 6, disconnected: 2 }, 0, 0),
  },
  lock: {
    ...correct,
    "flash-sale-two-workers": ran({ "201": 2, "409": 18 }, 2, -1),
    "memory-1f0c77aa": ran({ "200": 1, "201": 1, "409": 2, timeout: 2 }, 3, -1, { charges: 2, repeated: 1 }),
    "heldout-crowd-three-workers": ran({ "201": 4, "409": 31 }, 4, -2),
  },
} satisfies Record<string, Record<string, Ran>>;

export type Behaviour = keyof typeof behaviours | "infra";
