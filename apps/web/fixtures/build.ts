import type {
  AgentRun,
  CandidateState,
  CandidateSummary,
  CaseOrigin,
  CaseResult,
  ComparisonView,
  Decision,
  DemoReport,
  ExperimentState,
  ExperimentView,
  ForkcastEvent,
  Hypothesis,
  InvariantId,
  InvariantResult,
  PatchArtifact,
  ScenarioParams,
  Timeline,
  Verdict,
  WorkloadCase,
} from "../src/api/types.ts";

// Everything in this folder is invented so the interface can be worked on without a server.
export const SENTINEL = "forkcast-sample-fixture";

const START = Date.UTC(2026, 11, 30, 9, 0, 0);
const at = (seconds: number) => new Date(START + seconds * 1000).toISOString();
const hex = (seed: string, length: number) => {
  let out = "";
  let h = 2166136261;
  for (const letter of seed) h = Math.imul(h ^ letter.charCodeAt(0), 16777619) >>> 0;
  for (let i = 0; out.length < length; i += 1) {
    h = Math.imul(h ^ (seed.charCodeAt(i % seed.length) + i), 16777619) >>> 0;
    out += h.toString(16).padStart(8, "0");
  }
  return out.slice(0, length);
};

const invariants: InvariantId[] = [
  "stock_never_negative",
  "sales_within_stock",
  "stock_reconciles",
  "idempotent_requests",
  "no_orphan_order",
  "charges_match_orders",
  "responses_truthful",
];

const params = (p: Partial<ScenarioParams> = {}): ScenarioParams => ({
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
  ...p,
});

const workload = (
  case_id: string,
  title: string,
  origin: CaseOrigin,
  p: Partial<ScenarioParams>,
  extra: Partial<WorkloadCase> = {},
): WorkloadCase => ({
  case_id,
  title,
  origin,
  params: params(p),
  seeds: [11, 12, 13],
  invariants,
  latency_eligible: false,
  rationale: "",
  source_failure_id: null,
  ...extra,
});

export const cases = {
  flash: workload("flash-sale", "Flash sale, one process", "fixed", { auth_hold_for: 20 }),
  flashTwo: workload("flash-sale-two-workers", "Flash sale, two processes", "fixed", {
    auth_hold_for: 2,
    server_workers: 2,
  }),
  retry: workload("retry-storm", "The same request, three times at once", "fixed", {
    buyers: 1,
    initial_stock: 5,
    duplicates_per_request: 3,
    duplicate_timing: "concurrent",
    auth_hold_for: 3,
  }),
  crash: workload("payment-error", "The payment step fails for five buyers", "fixed", {
    buyers: 6,
    initial_stock: 3,
    auth_error_first: 5,
  }),
  steady: workload(
    "steady-sale",
    "Steady sale, nothing going wrong",
    "fixed",
    { buyers: 40, initial_stock: 20, arrival: "staggered", stagger_ms: 10 },
    { latency_eligible: true },
  ),
  memory: workload(
    "late-retry",
    "A retry after giving up, two processes",
    "memory",
    {
      buyers: 1,
      initial_stock: 5,
      duplicates_per_request: 2,
      duplicate_timing: "after_timeout",
      server_workers: 2,
    },
    {
      rationale: "An earlier sample experiment confirmed two orders for one request this way.",
      source_failure_id: "fail_sample0000000001",
    },
  ),
  searched: workload(
    "bulk-order-two-workers",
    "Orders of two against a stock of three, two processes",
    "generated",
    {
      buyers: 8,
      initial_stock: 3,
      quantity: 2,
      server_workers: 2,
      arrival: "shuffled",
      auth_hold_for: 2,
    },
    { rationale: "A lock that lives in one process does not cover the second one." },
  ),
  heldout: workload("heldout-three-left", "Three left, thirty buyers", "heldout", {
    buyers: 30,
    initial_stock: 3,
    server_workers: 3,
    auth_hold_for: 3,
  }),
};

type Behaviour = "race" | "process-lock" | "atomic" | "atomic-slow" | "leaky-refund" | "infra";

interface Ran {
  counts: Record<string, number>;
  orders: number;
  charges: number;
  p95: number;
}

function simulate(behaviour: Behaviour, c: WorkloadCase, trial: number): Ran {
  const p = c.params;
  const capacity = Math.floor(p.initial_stock / p.quantity);
  const willPay = p.buyers - p.auth_decline_first - p.auth_error_first;
  const right = Math.min(capacity, willPay);
  const base = { race: 31, "process-lock": 58, atomic: 34, "atomic-slow": 36.5, "leaky-refund": 38, infra: 0 };
  const p95 = base[behaviour] + trial * 0.7;
  const racy = behaviour === "race" || (behaviour === "process-lock" && p.server_workers > 1);
  if (p.duplicates_per_request > 1) {
    const doubled = racy ? p.duplicates_per_request : 1;
    return {
      counts: { "201": doubled, ...(doubled < p.duplicates_per_request ? { "200": p.duplicates_per_request - doubled } : {}) },
      orders: doubled,
      charges: doubled,
      p95,
    };
  }
  let sold = right;
  if (racy && p.auth_hold_for > 1)
    sold = behaviour === "race" ? Math.min(p.buyers, Math.max(p.auth_hold_for, right + 1)) : right + 1;
  const errors = p.auth_error_first;
  const counts: Record<string, number> = { "201": sold };
  if (errors) counts["503"] = errors;
  const rest = p.buyers - sold - errors;
  if (rest > 0) counts["409"] = rest;
  const leaked = behaviour === "leaky-refund" && c.origin !== "fixed" ? 2 : 0;
  return { counts, orders: sold, charges: sold + leaked, p95 };
}

function check(c: WorkloadCase, ran: Ran, stock: number): InvariantResult[] {
  const p = c.params;
  const sold = ran.orders * p.quantity;
  const row = (invariant: InvariantId, ok: boolean, expected: string, observed: string) => ({
    invariant,
    verdict: (ok ? "pass" : "fail") as Verdict,
    expected,
    observed,
  });
  const repeated = p.duplicates_per_request > 1 && ran.orders > 1;
  return [
    row("stock_never_negative", stock >= 0, "stock of 0 or more", `stock ${stock}`),
    row("sales_within_stock", sold <= p.initial_stock, `at most ${p.initial_stock} sold`, `${sold} sold`),
    row(
      "stock_reconciles",
      p.initial_stock === stock + sold,
      `${p.initial_stock} = stock + sold`,
      `${stock} + ${sold} = ${stock + sold}`,
    ),
    row(
      "idempotent_requests",
      !repeated,
      "at most 1 order for each request",
      repeated ? `${ran.orders} orders for one request` : "1 order at most",
    ),
    row("no_orphan_order", true, "every order from a sent request", `${ran.orders} of ${ran.orders}`),
    row(
      "charges_match_orders",
      ran.charges === ran.orders,
      `${ran.orders} charges for ${ran.orders} orders`,
      `${ran.charges} charges`,
    ),
    row("responses_truthful", true, "every confirmation has an order", `${ran.orders} of ${ran.orders}`),
  ];
}

function runCase(
  experiment: string,
  candidate: string,
  behaviour: Behaviour,
  c: WorkloadCase,
  trial: number,
  second: number,
): CaseResult {
  const shared = {
    result_id: `res_sample_${candidate}_${c.case_id}_${trial}`,
    experiment_id: experiment,
    timeline_id: `tl_sample_${candidate}_eval`,
    candidate_id: candidate,
    case_id: c.case_id,
    origin: c.origin,
    trial,
    seed: c.seeds[trial - 1] ?? 11,
    source_tree_sha256: hex(`${candidate}-tree`, 64),
    fixture_digest: hex("fixture", 64),
    workload_digest: hex(c.case_id, 64),
    evaluator_version: "sample-1",
    mode: "fake" as const,
    started_at: at(second),
  };
  if (behaviour === "infra")
    return {
      ...shared,
      verdict: "infra_error",
      invariants: [],
      requests_total: 0,
      status_counts: {},
      orders_committed: null,
      final_stock: null,
      charges_captured: null,
      latency: null,
      duration_ms: 30000,
      infrastructure_error: "The sandbox stopped answering before the shop started.",
      evidence: [],
    };
  const ran = simulate(behaviour, c, trial);
  const sold = ran.orders * c.params.quantity;
  const stock = Math.max(0, c.params.initial_stock - sold);
  const results = check(c, ran, stock);
  const samples = Object.values(ran.counts).reduce((a, b) => a + b, 0);
  return {
    ...shared,
    verdict: results.some((r) => r.verdict === "fail") ? "fail" : "pass",
    invariants: results,
    requests_total: samples,
    status_counts: ran.counts,
    orders_committed: ran.orders,
    final_stock: stock,
    charges_captured: ran.charges,
    latency: c.latency_eligible
      ? { samples, p50_ms: ran.p95 * 0.6, p95_ms: ran.p95, max_ms: ran.p95 * 1.4, low_confidence: samples < 100 }
      : null,
    duration_ms: 900 + trial * 40,
    infrastructure_error: null,
    evidence: [`${SENTINEL}: ${ran.orders} rows in orders, stock ${stock}`],
  };
}

const atomic: Hypothesis = {
  hypothesis_id: "hyp_sample_atomic",
  candidate_id: "atomic-update",
  title: "Take the stock in one statement",
  approach:
    "Reserve the unit with a single conditional update before charging, and release it if the payment does not go through.",
  rationale: "The database can refuse the second buyer by itself, however many processes are running.",
  expected_strength: "Works the same with one process or several.",
  risks: ["A crash between the reservation and the charge can strand a unit."],
  differs_by: "Relies on the database instead of a lock in the shop.",
};

const lock: Hypothesis = {
  hypothesis_id: "hyp_sample_lock",
  candidate_id: "process-lock",
  title: "One buyer at a time behind a lock",
  approach: "Hold a lock in the shop from the stock check until the order is written.",
  rationale: "Nothing can happen between the check and the write if only one buyer is inside.",
  expected_strength: "A small change that is easy to review.",
  risks: ["A lock in one process does not protect a second process.", "Every buyer waits for the payment step."],
  differs_by: "Keeps the original queries and controls who may run them.",
};

const reserve: Hypothesis = {
  hypothesis_id: "hyp_sample_reserve",
  candidate_id: "reserve-row",
  title: "Reserve first, confirm later",
  approach: "Write a pending order that holds the unit, charge, then confirm or cancel the order.",
  rationale: "The unit is spoken for before the slow payment call begins.",
  expected_strength: "Leaves a record of every attempt.",
  risks: ["Pending orders need a cleanup rule."],
  differs_by: "Adds an order state instead of a lock.",
};

interface Plan {
  slug: string;
  goal: string;
  state: ExperimentState;
  hypotheses: Hypothesis[];
  behaviours: Record<string, Behaviour>;
  cases: WorkloadCase[];
  decision?: Omit<Decision, "baseline" | "candidates" | "mode" | "experiment_id" | "decision_id">;
  states?: Record<string, CandidateState>;
  ranCases?: Record<string, number>;
  error?: string;
}

export interface Sample {
  view: ExperimentView;
  comparison: ComparisonView;
  events: ForkcastEvent[];
  patches: Record<string, string>;
}

const patchText = (candidate: string) => `diff --git a/demo/lastdrop/app/store.py b/demo/lastdrop/app/store.py
--- a/demo/lastdrop/app/store.py
+++ b/demo/lastdrop/app/store.py
@@ -21,10 +21,13 @@ def purchase(db, item_id, request_id, quantity):
     item = find_item(db, item_id)
-    if item.stock < quantity:
+    # ${SENTINEL} ${candidate}
+    taken = db.execute(
+        "UPDATE items SET stock = stock - ? WHERE item_id = ? AND stock >= ?",
+        (quantity, item_id, quantity),
+    ).rowcount
+    if taken == 0:
         return SoldOut()
     charge = authorise(request_id, item.price_cents * quantity)
-    db.execute("UPDATE items SET stock = ? WHERE item_id = ?", (item.stock - quantity, item_id))
     return confirm(db, item_id, request_id, quantity, charge)
`;

function summarise(id: string, results: CaseResult[], patch: PatchArtifact | null): CandidateSummary {
  const mine = results.filter((r) => r.candidate_id === id);
  const failed = mine.filter((r) => r.verdict === "fail");
  const other = mine.filter((r) => r.verdict !== "fail" && r.verdict !== "pass");
  const timed = mine.flatMap((r) => r.latency?.p95_ms ?? []);
  const reasons = new Set(
    failed.flatMap((r) =>
      r.invariants
        .filter((i) => i.verdict === "fail")
        .map((i) => `${r.case_id}: expected ${i.expected}, observed ${i.observed}`),
    ),
  );
  if (other.length) reasons.add("The sandbox stopped answering, so the required checks never ran.");
  const gate: Verdict = failed.length ? "fail" : other.length ? "infra_error" : "pass";
  return {
    candidate_id: id,
    qualified: gate === "pass" && id !== "control",
    gate_verdict: gate,
    rejection_reasons: [...reasons],
    metrics: [
      {
        metric: "p95_latency_ms",
        value: timed.length ? timed.reduce((a, b) => a + b, 0) / timed.length : null,
        unit: "ms",
        samples: timed.length * 40,
        low_confidence: timed.length * 40 < 100,
      },
      {
        metric: "patch_lines",
        value: patch ? patch.lines_added + patch.lines_removed : null,
        unit: "lines",
        samples: patch ? 1 : 0,
        low_confidence: false,
      },
    ],
    cases_passed: mine.filter((r) => r.verdict === "pass").length,
    cases_failed: failed.length,
    cases_other: other.length,
    patch_id: patch?.patch_id ?? null,
  };
}

function assemble(plan: Plan): Sample {
  const id = `exp_sample_${plan.slug}`;
  const finished = ["completed", "inconclusive", "cancelled", "failed"].includes(plan.state);
  const started = !["draft", "approval_required", "approved"].includes(plan.state);
  const ids = ["control", ...plan.hypotheses.map((h) => h.candidate_id)];
  const results: CaseResult[] = [];
  let second = 240;
  if (started)
    for (const candidate of ids) {
      const limit = plan.ranCases?.[candidate] ?? plan.cases.length;
      for (const c of plan.cases.slice(0, limit))
        for (let trial = 1; trial <= 3; trial += 1) {
          results.push(runCase(id, candidate, plan.behaviours[candidate] ?? "atomic", c, trial, second));
          second += 2;
        }
    }

  const patches: PatchArtifact[] = [];
  const texts: Record<string, string> = {};
  const runs: AgentRun[] = [];
  const timelines: Timeline[] = [];
  const line = (
    candidate: string,
    role: Timeline["role"],
    state: CandidateState,
    more: Partial<Timeline> = {},
  ): Timeline => ({
    timeline_id: role === "evaluation" ? `tl_sample_${candidate}_eval` : `tl_sample_${candidate}`,
    experiment_id: id,
    parent_id: null,
    role,
    candidate_id: candidate,
    hypothesis_id: plan.hypotheses.find((h) => h.candidate_id === candidate)?.hypothesis_id ?? null,
    checkpoint_id: "sample-checkpoint-v1",
    sandbox_name: `sample-${candidate}${role === "evaluation" ? "-eval" : ""}`,
    sandbox_id: `sample-id-${hex(candidate + role, 8)}`,
    mode: "fake",
    base_commit: hex("commit", 40),
    state,
    started_at: at(60),
    ended_at: finished ? at(230) : null,
    patch_id: null,
    agent_run_id: null,
    error: null,
    ...more,
  });

  if (started) {
    for (const candidate of ids) {
      const mine = results.filter((r) => r.candidate_id === candidate);
      const failed = mine.some((r) => r.verdict === "fail");
      const broken = mine.some((r) => r.verdict === "infra_error");
      const state: CandidateState =
        plan.states?.[candidate] ?? (broken ? "error" : failed ? "rejected" : "qualified");
      const hasPatch =
        candidate !== "control" && !["queued", "provisioning", "implementing"].includes(state);
      const patchId = `pat_sample_${candidate}`;
      const runId = `run_sample_${candidate}`;
      if (hasPatch) {
        texts[`art_sample_${candidate}`] = patchText(candidate);
        patches.push({
          patch_id: patchId,
          experiment_id: id,
          candidate_id: candidate,
          base_commit: hex("commit", 40),
          sha256: hex(`${id}-${candidate}`, 64),
          size_bytes: patchText(candidate).length,
          changed_paths: ["demo/lastdrop/app/store.py"],
          lines_added: 6,
          lines_removed: 2,
          has_binary: false,
          origin: "test_only",
          validation: { accepted: true, reasons: [], applied_tree_sha256: hex(`${candidate}-tree`, 64) },
        });
        runs.push({
          agent_run_id: runId,
          experiment_id: id,
          candidate_id: candidate,
          adapter: "fake",
          model: null,
          exit_code: 0,
          timed_out: false,
          duration_seconds: 74,
          usage: { input_tokens: null, output_tokens: null, cost_usd: null },
          notes: "Sample note. No coding agent wrote this.",
          log_tail: "sample log line",
        });
      }
      timelines.push(
        line(candidate, candidate === "control" ? "control" : "candidate", state, {
          patch_id: hasPatch ? patchId : null,
          agent_run_id: hasPatch ? runId : null,
          error: broken ? "The evaluation sandbox stopped answering." : null,
        }),
      );
      if (mine.length)
        timelines.push(
          line(candidate, "evaluation", state, {
            parent_id: `tl_sample_${candidate}`,
            started_at: at(230),
            ended_at: finished ? at(400) : null,
          }),
        );
    }
  }

  const summaries = ids.map((c) =>
    summarise(c, results, patches.find((p) => p.candidate_id === c) ?? null),
  );
  const [baseline, ...candidates] = summaries;
  const decision: Decision | null =
    plan.decision && baseline
      ? { decision_id: `dec_sample_${plan.slug}`, experiment_id: id, mode: "fake", baseline, candidates, ...plan.decision }
      : null;

  const planned = plan.cases.filter((c) => c.origin === "fixed");
  const spec: ExperimentView["spec"] = {
    schema_version: "1.0.0",
    experiment_id: id,
    project_id: "prj_sample0000000001",
    goal: plan.goal,
    issue: {
      repo_owner: "sample-owner",
      repo_name: "sample-shop",
      number: 7,
      title: "Checkout can sell the last item more than once",
      body: "Two buyers who click at the same moment can both get a confirmation for the last item.",
      html_url: "https://github.com/sample-owner/sample-shop/issues/7",
      state: "open",
      source: "local_fixture",
      evidence_id: null,
    },
    base_commit: hex("commit", 40),
    fixture_id: "sample-shop-v1",
    fixture_digest: hex("fixture", 64),
    lockfile_digest: hex("lock", 64),
    evaluator_version: "sample-1",
    checkpoint_id: started ? "sample-checkpoint-v1" : null,
    mode: "fake",
    hypotheses: plan.hypotheses,
    objective: { metric: "p95_latency_ms", direction: "minimize", unit: "ms", noise_floor_pct: 10, secondary: ["patch_lines"] },
    constraints: invariants.map((invariant) => ({
      constraint_id: invariant.replaceAll("_", "-"),
      description: `The run must satisfy ${invariant.replaceAll("_", " ")}.`,
      invariant,
      provenance: "built-in",
    })),
    initial_cases: planned,
    heldout_suite_version: "sample-heldout-1",
    heldout_suite_digest: hex("heldout", 64),
    trials: 3,
    allowed_paths: ["demo/lastdrop/app/**"],
    forbidden_paths: ["demo/lastdrop/app/authoriser_client.py", "evaluation/**"],
    budget: {
      max_candidates: 2,
      max_refinement_rounds: 0,
      max_live_sandboxes: 3,
      max_concurrent_workers: 2,
      per_worker_seconds: 300,
      wall_clock_seconds: 900,
      max_model_usd: 2,
    },
    planner_model: null,
    created_at: at(0),
  };

  const events: ForkcastEvent[] = [];
  const emit = (second_: number, type: ForkcastEvent["type"], message: string, more: Partial<ForkcastEvent> = {}) =>
    events.push({
      schema_version: "1.0.0",
      seq: events.length + 1,
      experiment_id: id,
      type,
      timeline_id: null,
      candidate_id: null,
      message,
      data: {},
      mode: "fake",
      at: at(second_),
      ...more,
    });
  emit(0, "experiment.created", "Experiment created.");
  emit(4, "plan.ready", "The plan is ready for approval.");
  if (started) {
    emit(20, "plan.approved", "The owner approved the plan.");
    emit(24, "experiment.state", "Preparing the computer.", { data: { state: "preparing" } });
    emit(48, "template.ready", "The shop is installed and starts.", { data: { sandbox_name: "sample-template" } });
    emit(52, "checkpoint.created", "Saved the computer.", { data: { checkpoint_id: "sample-checkpoint-v1" } });
    for (const t of timelines.filter((x) => x.role !== "evaluation"))
      emit(60, "sprite.forked", `Forked ${t.sandbox_name}.`, { timeline_id: t.timeline_id, candidate_id: t.candidate_id });
    for (const run of runs)
      emit(66, "worker.started", "The coding agent started.", { candidate_id: run.candidate_id });
    for (const p of patches)
      emit(150, "patch.ready", `Patch collected, ${p.lines_added + p.lines_removed} lines.`, { candidate_id: p.candidate_id });
    for (const r of results)
      emit(240 + results.indexOf(r) * 2, "evaluation.case.completed", `${r.case_id}, trial ${r.trial}: ${r.verdict}.`, {
        candidate_id: r.candidate_id,
        timeline_id: r.timeline_id,
        data: { case_id: r.case_id, trial: r.trial, verdict: r.verdict },
      });
    if (decision) emit(420, "decision.ready", "The decision is ready.", { data: { outcome: decision.outcome } });
    if (finished) emit(430, "cleanup.completed", "Temporary computers were removed.");
  }

  const view: ExperimentView = {
    spec,
    state: plan.state,
    approval: started
      ? { experiment_id: id, approved_by: "owner", spec_sha256: hex(`${id}-spec`, 64), approved_at: at(20) }
      : null,
    cancel_requested: plan.state === "cancelled",
    timelines,
    patches,
    agent_runs: runs,
    generated_cases: plan.cases.filter((c) => c.origin === "generated" || c.origin === "memory"),
    decision,
    artifacts: [
      ...patches.map((p) => ({
        artifact_id: `art_sample_${p.candidate_id}`,
        experiment_id: id,
        kind: "patch" as const,
        filename: `${p.candidate_id}.patch`,
        media_type: "text/x-diff",
        size_bytes: p.size_bytes,
        sha256: p.sha256,
      })),
      ...(decision
        ? [
            {
              artifact_id: "art_sample_results",
              experiment_id: id,
              kind: "results" as const,
              filename: "results.json",
              media_type: "application/json",
              size_bytes: 48211,
              sha256: hex("results", 64),
            },
          ]
        : []),
    ],
    last_event_seq: events.length,
    error: plan.error ?? null,
  };
  return {
    view,
    comparison: { experiment_id: id, mode: "fake", objective: spec.objective ?? { metric: "p95_latency_ms", direction: "minimize", unit: "ms", noise_floor_pct: 10 }, cases: plan.cases, results, decision },
    events,
    patches: texts,
  };
}

const goal = "Stop the checkout from selling the last item twice without making buyers wait longer.";
const every = Object.values(cases);
const limits = ["Three trials for each case.", "One machine size, one database engine."];

export const samples = {
  win: assemble({
    slug: "win",
    goal,
    state: "completed",
    hypotheses: [atomic, lock],
    behaviours: { control: "race", "atomic-update": "atomic", "process-lock": "process-lock" },
    cases: every,
    decision: {
      outcome: "recommended",
      recommended_candidate: "atomic-update",
      tied_candidates: [],
      recommended_patch_id: "pat_sample_atomic-update",
      explanation:
        "Taking the stock in one statement passed every case in every trial. The lock held with one process and oversold as soon as there were two.",
      trade_offs: ["The recommended fix is about 10% slower than the broken shop on a steady sale."],
      coverage_limits: limits,
      counterexample_found: true,
      counterexample_case_ids: ["bulk-order-two-workers"],
      heldout_confirmed: true,
      decided_at: at(420),
    },
  }),
  "no-winner": assemble({
    slug: "no-winner",
    goal,
    state: "completed",
    hypotheses: [lock, reserve],
    behaviours: { control: "race", "process-lock": "process-lock", "reserve-row": "leaky-refund" },
    cases: every,
    decision: {
      outcome: "no_winner",
      recommended_candidate: null,
      tied_candidates: [],
      recommended_patch_id: null,
      explanation:
        "Both fixes failed at least one required check. The lock oversold with two processes, and the reservation kept charges for orders it had cancelled.",
      trade_offs: [],
      coverage_limits: limits,
      counterexample_found: true,
      counterexample_case_ids: ["bulk-order-two-workers"],
      heldout_confirmed: false,
      decided_at: at(420),
    },
  }),
  tie: assemble({
    slug: "tie",
    goal,
    state: "completed",
    hypotheses: [atomic, reserve],
    behaviours: { control: "race", "atomic-update": "atomic", "reserve-row": "atomic-slow" },
    cases: every,
    decision: {
      outcome: "tie",
      recommended_candidate: null,
      tied_candidates: ["atomic-update", "reserve-row"],
      recommended_patch_id: null,
      explanation:
        "Both fixes passed every check. Their slow response times are closer than the 10% limit and the patches are the same size.",
      trade_offs: ["The reservation leaves a record of every attempt, which the single statement does not."],
      coverage_limits: limits,
      counterexample_found: false,
      counterexample_case_ids: [],
      heldout_confirmed: true,
      decided_at: at(420),
    },
  }),
  inconclusive: assemble({
    slug: "inconclusive",
    goal,
    state: "inconclusive",
    hypotheses: [atomic, lock],
    behaviours: { control: "race", "atomic-update": "infra", "process-lock": "process-lock" },
    cases: every.slice(0, 5),
    decision: {
      outcome: "inconclusive",
      recommended_candidate: null,
      tied_candidates: [],
      recommended_patch_id: null,
      explanation:
        "One fix failed and the other was never tested, because its computer stopped answering. That is not evidence against the fix.",
      trade_offs: [],
      coverage_limits: ["No result exists for the single statement fix.", ...limits],
      counterexample_found: false,
      counterexample_case_ids: [],
      heldout_confirmed: false,
      decided_at: at(420),
    },
  }),
  running: assemble({
    slug: "running",
    goal,
    state: "evaluating",
    hypotheses: [atomic, lock],
    behaviours: { control: "race", "atomic-update": "atomic", "process-lock": "process-lock" },
    cases: every.slice(0, 5),
    states: { control: "verifying", "atomic-update": "verifying", "process-lock": "implementing" },
    ranCases: { control: 5, "atomic-update": 2, "process-lock": 0 },
  }),
  approval: assemble({
    slug: "approval",
    goal,
    state: "approval_required",
    hypotheses: [atomic, lock],
    behaviours: {},
    cases: every.slice(0, 5),
  }),
  cancelled: assemble({
    slug: "cancelled",
    goal,
    state: "cancelled",
    hypotheses: [atomic, lock],
    behaviours: { control: "race" },
    cases: every.slice(0, 5),
    states: { control: "cancelled", "atomic-update": "cancelled", "process-lock": "cancelled" },
    ranCases: { control: 1, "atomic-update": 0, "process-lock": 0 },
  }),
  failed: assemble({
    slug: "failed",
    goal,
    state: "failed",
    hypotheses: [atomic, lock],
    behaviours: {},
    cases: every.slice(0, 5),
    states: { control: "error", "atomic-update": "cancelled", "process-lock": "cancelled" },
    ranCases: { control: 0, "atomic-update": 0, "process-lock": 0 },
    error: "The unpatched shop did not start on the saved computer, so there was nothing to compare against.",
  }),
} satisfies Record<string, Sample>;

export type SampleName = keyof typeof samples;

export function toDemo(sample: Sample): DemoReport {
  return {
    schema_version: "1.0.0",
    recorded_at: at(440),
    source_commit: hex("source", 40),
    is_replay: true,
    experiment: sample.view,
    comparison: sample.comparison,
    events: sample.events,
    connector_evidence: [
      {
        evidence_id: "evd_sample_github",
        provider: "github",
        operation: "issues.get",
        status_code: 200,
        outcome: "ok",
        resource_id: "sample-owner/sample-shop#7",
        response_sha256: hex("issue", 64),
        via: "test_double",
        verified_at: at(2),
      },
    ],
    memory_matches: [
      {
        record: {
          failure_id: "fail_sample0000000001",
          project_id: "prj_sample0000000001",
          description: "A retry sent after the buyer gave up was confirmed as a second order.",
          architecture: "HTTP shop, one database file, two processes",
          scenario: cases.memory.params,
          case_id: "late-retry",
          result_id: "res_sample_old",
          experiment_id: "exp_sample_earlier",
          candidate_id: "control",
          invariant: "idempotent_requests",
          observed: "2 orders for one request",
          verified: true,
          mode: "fake",
          embedding_version: null,
          created_at: at(-86400),
        },
        score: 0.82,
        match_type: "structured",
        reason: "Same shop layout, and both involve a repeated request.",
      },
    ],
  };
}
