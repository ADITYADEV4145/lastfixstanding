import type {
  AgentRun,
  ArtifactRef,
  CandidateState,
  CandidateSummary,
  CaseResult,
  ComparisonView,
  Decision,
  DemoReport,
  ExperimentState,
  ExperimentView,
  FailureRecord,
  ForkcastEvent,
  Hypothesis,
  InvariantId,
  InvariantResult,
  Objective,
  PatchArtifact,
  Timeline,
  Verdict,
  WorkloadCase,
} from "../src/api/types.ts";
import { type Behaviour, behaviours, cases, invariants, type Ran } from "./cases.ts";
import { atomicPatch, leasePatch, lockPatch } from "./patches.ts";

export { cases };

// Everything in this folder is invented so the interface can be worked on without a server.
// Its shape follows the engine: the same events, case names, answers and wording.
export const SENTINEL = "forkcast-sample-fixture";

const START = Date.UTC(2026, 11, 30, 9, 0, 0);
const at = (seconds: number) => new Date(START + seconds * 1000).toISOString();

function hex(seed: string, length: number) {
  let out = "";
  let h = 2166136261;
  for (const letter of seed) h = Math.imul(h ^ letter.charCodeAt(0), 16777619) >>> 0;
  for (let i = 0; out.length < length; i += 1) {
    h = Math.imul(h ^ (seed.charCodeAt(i % seed.length) + i), 16777619) >>> 0;
    out += h.toString(16).padStart(8, "0");
  }
  return out.slice(0, length);
}

const evaluator = "lastdrop-sample";
const commit = hex("commit", 40);
const checkpoint = "sample-checkpoint-v1";
const template = "fcx-tmpl-sample";
const speed: Objective = {
  metric: "p95_latency_ms",
  direction: "minimize",
  unit: "ms",
  noise_floor_pct: 10,
  secondary: ["patch_lines"],
};

const atomic: Hypothesis = {
  hypothesis_id: "hyp_sample_atomic",
  candidate_id: "atomic-decrement",
  title: "Take the stock in one statement",
  approach:
    "Reduce the stock with one conditional UPDATE before asking for the money, and put it back if the payment is refused.",
  rationale: "The database refuses the second buyer by itself, however many processes are running.",
  expected_strength: "Works the same with one process or several.",
  risks: ["A crash after the update and before the order can strand a unit."],
  differs_by: "Relies on one database statement and code that undoes it.",
};

const lease: Hypothesis = {
  hypothesis_id: "hyp_sample_lease",
  candidate_id: "leased-reservation",
  title: "Reserve with a time limit",
  approach:
    "Write a reservation that holds the unit for three seconds, charge, then confirm it. A sweeper frees reservations nobody confirmed.",
  rationale: "The unit is spoken for before the slow payment call, and a dead purchase lets go of it.",
  expected_strength: "Recovers by itself after a crash.",
  risks: ["More code than the other fix.", "A payment slower than the limit loses its unit."],
  differs_by: "Adds an order state that expires instead of undoing work in code.",
};

const lock: Hypothesis = {
  hypothesis_id: "hyp_sample_lock",
  candidate_id: "process-lock",
  title: "One buyer at a time behind a lock",
  approach: "Hold a lock in the shop from the stock check until the order is written.",
  rationale: "Nothing can happen between the check and the write if only one buyer is inside.",
  expected_strength: "A small change that is easy to review.",
  risks: ["A lock in one process does not protect a second process."],
  differs_by: "Keeps the original queries and controls who may run them.",
};

const texts: Record<string, string> = {
  "atomic-decrement": atomicPatch,
  "leased-reservation": leasePatch,
  "process-lock": lockPatch,
};
const typical: Record<Behaviour, number> = {
  race: 118,
  strands: 92,
  correct: 74,
  nearly: 77,
  lock: 420,
  infra: 0,
};

function spread(seed: string, middle: number): number[] {
  return Array.from({ length: 40 }, (_, i) => {
    const share = Number.parseInt(hex(`${seed}${i}`, 6), 16) / 0xffffff;
    return Math.round(middle * (0.55 + share * 0.9 + share ** 9 * 1.1) * 10) / 10;
  });
}

const rank = (values: number[], share: number) =>
  [...values].sort((a, b) => a - b)[Math.max(0, Math.ceil(values.length * share) - 1)] ?? null;

function check(c: WorkloadCase, ran: Ran): InvariantResult[] {
  const initial = c.params.initial_stock ?? 1;
  const sold = ran.orders * (c.params.quantity ?? 1);
  const row = (invariant: InvariantId, ok: boolean, expected: string, observed: string) => ({
    invariant,
    verdict: (ok ? "pass" : "fail") as Verdict,
    expected,
    observed,
  });
  return [
    row("stock_never_negative", ran.stock >= 0, "final stock of zero or more", `final stock ${ran.stock}`),
    row("sales_within_stock", sold <= initial, `at most ${initial} sold`, `${sold} sold in ${ran.orders} confirmed orders`),
    row(
      "stock_reconciles",
      initial === ran.stock + sold,
      `stock plus confirmed quantity equals ${initial}`,
      `stock ${ran.stock} plus confirmed ${sold} is ${ran.stock + sold}`,
    ),
    row(
      "idempotent_requests",
      !ran.repeated,
      "at most one confirmed order for each request_id",
      ran.repeated
        ? `${ran.repeated} requests have several orders, up to ${c.params.duplicates_per_request} each`
        : "no request has more than one order",
    ),
    row("no_orphan_order", true, "every confirmed order matches a request that was sent", "all orders explained"),
    row(
      "charges_match_orders",
      ran.charges === ran.orders,
      "live charges and confirmed orders match one to one",
      ran.charges === ran.orders
        ? `${ran.orders} orders, ${ran.charges} live charges`
        : `${ran.orders - ran.charges} confirmed orders without a live charge`,
    ),
    row(
      "responses_truthful",
      true,
      "every answer is allowed by the contract and matches the database",
      "all answers match",
    ),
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
  const base = {
    result_id: `res_sample_${candidate}_${c.case_id}_${trial}`,
    experiment_id: experiment,
    timeline_id: candidate === "control" ? "tl_sample_control" : `tl_sample_${candidate}_eval`,
    candidate_id: candidate,
    case_id: c.case_id,
    origin: c.origin,
    trial,
    seed: c.seeds[trial - 1] ?? 11,
    fixture_digest: hex("fixture", 64),
    workload_digest: hex(`${c.case_id}-${trial}`, 64),
    evaluator_version: evaluator,
    mode: "fake" as const,
    started_at: at(second),
  };
  if (behaviour === "infra")
    return {
      ...base,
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
      source_tree_sha256: null,
    };
  const table: Record<string, Ran> = behaviours[behaviour];
  const ran = table[c.case_id];
  if (!ran) throw new Error(`no sample outcome for ${c.case_id}`);
  const results = check(c, ran);
  const values = c.latency_eligible ? spread(`${candidate}${trial}`, typical[behaviour]) : [];
  return {
    ...base,
    verdict: results.some((r) => r.verdict === "fail") ? "fail" : "pass",
    invariants: results,
    requests_total: Object.values(ran.counts).reduce((a, b) => a + b, 0),
    status_counts: ran.counts,
    orders_committed: ran.orders,
    final_stock: ran.stock,
    charges_captured: ran.charges,
    latency: values.length
      ? {
          samples: values.length,
          p50_ms: rank(values, 0.5),
          p95_ms: rank(values, 0.95),
          max_ms: Math.max(...values),
          low_confidence: true,
          values_ms: values,
        }
      : null,
    duration_ms: 500 + trial * 40,
    infrastructure_error: null,
    evidence: [`${SENTINEL}: ${ran.orders} rows in orders, stock ${ran.stock}`],
    source_tree_sha256: hex(`${candidate}-tree`, 64),
  };
}

interface Plan {
  slug: string;
  state: ExperimentState;
  hypotheses: Hypothesis[];
  behaviours: Record<string, Behaviour>;
  cases?: WorkloadCase[];
  outcome?: Pick<Decision, "outcome" | "explanation"> & Partial<Decision>;
  states?: Record<string, CandidateState>;
  limit?: Record<string, number>;
  secondary?: Objective["secondary"];
  error?: string;
  /** Fixes whose patch was turned down, and why. */
  refused?: Record<string, string>;
  /** Fixes whose fork stopped before there was a patch, and what the server said. */
  lost?: Record<string, string>;
  /** Fixes were written one after the other. */
  serial?: boolean;
}

export interface Sample {
  view: ExperimentView;
  comparison: ComparisonView;
  events: ForkcastEvent[];
  patches: Record<string, string>;
}

const phases = [["fixed"], ["memory", "generated"], ["heldout"]];

/** Three trials of every case, phase by phase. A fix that has failed is not given the held-out cases. */
function runAll(plan: Plan, id: string, ids: string[]): CaseResult[] {
  const results: CaseResult[] = [];
  const list = plan.cases ?? Object.values(cases);
  let second = 268;
  for (const phase of phases) {
    const failed = new Set(results.filter((r) => r.verdict !== "pass").map((r) => r.candidate_id));
    for (const c of list.filter((x) => phase.includes(x.origin)))
      for (let trial = 1; trial <= 3; trial += 1)
        for (const candidate of ids) {
          if (list.indexOf(c) >= (plan.limit?.[candidate] ?? list.length)) continue;
          if (plan.refused?.[candidate] || plan.lost?.[candidate]) continue;
          if (phase[0] === "heldout" && candidate !== "control" && failed.has(candidate)) continue;
          results.push(runCase(id, candidate, plan.behaviours[candidate] ?? "correct", c, trial, second));
          second += 1.2;
        }
  }
  return results;
}

function summarise(
  id: string,
  list: WorkloadCase[],
  results: CaseResult[],
  patch: PatchArtifact | null,
): CandidateSummary {
  const mine = results.filter((r) => r.candidate_id === id);
  const verdictOf = (c: WorkloadCase): Verdict => {
    const trials = mine.filter((r) => r.case_id === c.case_id);
    if (trials.length === 0) return "unknown";
    return (["fail", "infra_error"] as const).find((v) => trials.some((r) => r.verdict === v)) ?? "pass";
  };
  const verdicts = list.map(verdictOf);
  const count = (v: Verdict) => verdicts.filter((x) => x === v).length;
  const reasons = list
    .filter((c) => verdictOf(c) === "fail")
    .map((c) => {
      const broken = mine.find((r) => r.case_id === c.case_id)?.invariants.filter((i) => i.verdict === "fail") ?? [];
      return `${c.case_id}: broke ${broken.map((i) => i.invariant).join(", ")} in 3 of 3 trials. ${broken[0]?.invariant}: ${broken[0]?.observed}`;
    });
  const infra = count("infra_error");
  if (infra) reasons.push("The sandbox stopped answering, so the required checks never ran.");
  if (id !== "control" && list.some((c) => c.origin === "heldout" && verdictOf(c) === "unknown"))
    reasons.push("the held-out suite has not been run");
  const gate: Verdict = count("fail") ? "fail" : infra ? "infra_error" : count("unknown") ? "unknown" : "pass";
  const values = mine.flatMap((r) => r.latency?.values_ms ?? []);
  return {
    candidate_id: id,
    qualified: gate === "pass" && id !== "control",
    gate_verdict: gate,
    rejection_reasons: reasons,
    metrics: [
      {
        metric: "p95_latency_ms",
        value: rank(values, 0.95),
        unit: "ms",
        samples: values.length,
        low_confidence: values.length < 100,
      },
      {
        metric: "patch_lines",
        value: patch ? patch.lines_added + patch.lines_removed : null,
        unit: "lines",
        samples: patch ? 1 : 0,
        low_confidence: !patch,
      },
    ],
    cases_passed: count("pass"),
    cases_failed: count("fail"),
    cases_other: verdicts.length - count("pass") - count("fail"),
    patch_id: patch?.patch_id ?? null,
  };
}

function patchOf(experiment: string, candidate: string): PatchArtifact {
  const text = texts[candidate] ?? "";
  const lines = text.split("\n");
  return {
    patch_id: `pat_sample_${candidate}`,
    experiment_id: experiment,
    candidate_id: candidate,
    base_commit: commit,
    sha256: hex(`${experiment}-${candidate}`, 64),
    size_bytes: text.length,
    changed_paths: [...text.matchAll(/^\+\+\+ b\/(.+)$/gm)].map((m) => m[1] ?? ""),
    lines_added: lines.filter((l) => l.startsWith("+") && !l.startsWith("+++")).length,
    lines_removed: lines.filter((l) => l.startsWith("-") && !l.startsWith("---")).length,
    has_binary: false,
    origin: "test_only",
    validation: { accepted: true, reasons: [], applied_tree_sha256: hex(`${candidate}-tree`, 64) },
  };
}

const earlier: FailureRecord = {
  failure_id: "fail_sample0000000001",
  project_id: "prj_sample0000000001",
  description: "A retry sent after the buyer gave up was confirmed as a second order.",
  architecture: "HTTP shop, one database file, two processes",
  scenario: cases.memory.params,
  case_id: "retry-after-timeout",
  result_id: "res_sample_old",
  experiment_id: "exp_sample_earlier",
  candidate_id: "control",
  invariant: "idempotent_requests",
  observed: "2 requests have several orders, up to 2 each",
  verified: true,
  mode: "fake",
  embedding_version: null,
  created_at: at(-86400),
};

export const records: FailureRecord[] = [
  earlier,
  {
    ...earlier,
    failure_id: "fail_sample0000000002",
    description: "Stock taken before a crash was never given back.",
    scenario: cases.crash.params,
    case_id: "probe-d0e92d3f",
    candidate_id: "atomic-decrement",
    invariant: "stock_reconciles",
    observed: "stock 1 plus confirmed 0 is 1",
    experiment_id: "exp_sample_win",
    created_at: at(424),
  },
];

const goal = "Stop the checkout from selling the last item twice without making buyers wait longer.";
const over: ExperimentState[] = ["completed", "inconclusive", "cancelled", "failed"];

function assemble(plan: Plan): Sample {
  const objective: Objective = { ...speed, ...(plan.secondary && { secondary: plan.secondary }) };
  const id = `exp_sample_${plan.slug}`;
  const list = plan.cases ?? Object.values(cases);
  const finished = over.includes(plan.state);
  const started = !["draft", "approval_required", "approved"].includes(plan.state);
  const ids = ["control", ...plan.hypotheses.map((h) => h.candidate_id)];
  const results = started ? runAll(plan, id, ids) : [];
  const patches: PatchArtifact[] = [];
  const runs: AgentRun[] = [];
  const timelines: Timeline[] = [];

  const stateOf = (candidate: string): CandidateState => {
    const forced = plan.states?.[candidate];
    if (forced) return forced;
    if (candidate === "control") return "measured";
    if (plan.refused?.[candidate]) return "rejected";
    if (plan.lost?.[candidate]) return "error";
    const mine = results.filter((r) => r.candidate_id === candidate);
    if (mine.some((r) => r.verdict === "infra_error")) return "error";
    return mine.some((r) => r.verdict === "fail") ? "rejected" : "qualified";
  };
  const line = (candidate: string, role: Timeline["role"], number: number, more: Partial<Timeline>): Timeline => {
    const short = role === "control" ? "ctrl" : role === "candidate" ? "cand" : "eval";
    return {
      timeline_id: role === "evaluation" ? `tl_sample_${candidate}_eval` : `tl_sample_${candidate}`,
      experiment_id: id,
      parent_id: null,
      role,
      candidate_id: candidate,
      hypothesis_id: plan.hypotheses.find((h) => h.candidate_id === candidate)?.hypothesis_id ?? null,
      checkpoint_id: checkpoint,
      sandbox_name: `fcx-${short}-sample-${number}`,
      sandbox_id: `sample-id-${hex(candidate + role, 8)}`,
      mode: "fake",
      base_commit: commit,
      state: stateOf(candidate),
      started_at: at(112),
      ended_at: finished ? at(262) : null,
      patch_id: null,
      agent_run_id: null,
      error: null,
      ...more,
    };
  };

  if (started)
    ids.forEach((candidate, i) => {
      const state = stateOf(candidate);
      const wrote = candidate !== "control" && !plan.lost?.[candidate] && !["queued", "provisioning", "implementing", "cancelled"].includes(state);
      if (wrote) {
        const patch = patchOf(id, candidate);
        const reason = plan.refused?.[candidate];
        if (reason) patch.validation = { accepted: false, reasons: [reason], applied_tree_sha256: null };
        patches.push(patch);
        runs.push({
          agent_run_id: `run_sample_${candidate}`,
          experiment_id: id,
          candidate_id: candidate,
          adapter: "fake",
          model: null,
          exit_code: 0,
          timed_out: false,
          duration_seconds: 60 + i * 34,
          usage: { input_tokens: null, output_tokens: null, cost_usd: null },
          notes: "Sample note. No coding agent wrote this.",
          log_tail: "",
        });
      }
      const mine = results.some((r) => r.candidate_id === candidate);
      const broken = state === "error";
      timelines.push(
        line(candidate, candidate === "control" ? "control" : "candidate", i || 1, {
          patch_id: wrote ? `pat_sample_${candidate}` : null,
          agent_run_id: wrote ? `run_sample_${candidate}` : null,
          ...(candidate === "control" && mine && { started_at: at(266), ended_at: finished ? at(410) : null }),
          error: broken && candidate === "control" ? "The shop did not start." : (plan.lost?.[candidate] ?? null),
        }),
      );
      if (mine && candidate !== "control")
        timelines.push(
          line(candidate, "evaluation", i, {
            parent_id: `tl_sample_${candidate}`,
            patch_id: `pat_sample_${candidate}`,
            started_at: at(266),
            ended_at: finished ? at(412) : null,
            error: broken ? "The evaluation sandbox stopped answering." : null,
          }),
        );
    });

  const [baseline, ...candidates] = ids.map((c) =>
    summarise(c, list, results, patches.find((p) => p.candidate_id === c) ?? null),
  );
  const survivors = (candidate: string) =>
    results.every((r) => r.candidate_id !== candidate || r.origin !== "fixed" || r.verdict === "pass");
  const found = list
    .filter((c) => c.origin === "generated" || c.origin === "memory")
    .map((c) => ({
      id: c.case_id,
      broke: plan.hypotheses
        .map((h) => h.candidate_id)
        .filter(
          (h) =>
            survivors(h) &&
            results.some((r) => r.candidate_id === h && r.case_id === c.case_id && r.verdict === "fail"),
        ),
    }))
    .filter((c) => c.broke.length > 0);
  const decision: Decision | null =
    plan.outcome && baseline
      ? {
          decision_id: `dec_sample_${plan.slug}`,
          experiment_id: id,
          mode: "fake",
          baseline,
          candidates,
          recommended_candidate: null,
          recommended_patch_id: null,
          tied_candidates: [],
          trade_offs: [],
          coverage_limits: [
            "A crash after a charge is captured and before its order is written was not tested.",
            "One item, one database file and one machine. Nothing here speaks for several hosts.",
          ],
          counterexample_found: found.length > 0,
          counterexample_case_ids: found.map((c) => c.id),
          heldout_confirmed: candidates.some((c) => c.qualified),
          decided_at: at(416),
          ...plan.outcome,
        }
      : null;

  const spec: ExperimentView["spec"] = {
    schema_version: "1.1.0",
    experiment_id: id,
    project_id: "prj_sample0000000001",
    goal,
    issue: {
      repo_owner: "sample-owner",
      repo_name: "sample-shop",
      number: 7,
      title: "Checkout can sell the last item more than once",
      body: "Two buyers who click at the same moment can both get a confirmation for the last item. We found 20 confirmed orders for one unit after last night's sale.",
      html_url: "https://github.com/sample-owner/sample-shop/issues/7",
      state: "open",
      source: "local_fixture",
      evidence_id: null,
    },
    base_commit: commit,
    fixture_id: "sample-shop-v1",
    fixture_digest: hex("fixture", 64),
    lockfile_digest: hex("lock", 64),
    evaluator_version: evaluator,
    checkpoint_id: started ? checkpoint : null,
    mode: "fake",
    hypotheses: plan.hypotheses,
    objective,
    constraints: invariants.map((invariant) => ({
      constraint_id: invariant.replaceAll("_", "-"),
      description: rules[invariant],
      invariant,
      provenance: "built-in",
    })),
    initial_cases: list.filter((c) => c.origin === "fixed"),
    heldout_suite_version: "sample-heldout-1",
    heldout_suite_digest: hex("heldout", 64),
    trials: 3,
    allowed_paths: ["demo/lastdrop/app/**"],
    forbidden_paths: ["demo/lastdrop/app/authoriser_client.py"],
    budget: {
      max_candidates: 3,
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

  const receipts: ExperimentView["connector_evidence"] = [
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
  ];

  const events = eventsOf(plan, id, { timelines, patches, runs, results, list, decision, found, receipts, started, finished });
  const file = (
    kind: ArtifactRef["kind"],
    name: string,
    filename: string,
    size: number,
    sha256: string,
  ): ArtifactRef => ({
    artifact_id: `art_sample_${name}`,
    experiment_id: id,
    kind,
    filename,
    media_type: kind === "patch" ? "text/x-diff" : "application/json",
    size_bytes: size,
    sha256,
  });
  const tree = hex("template-tree", 64);

  return {
    view: {
      spec,
      state: plan.state,
      approval: started
        ? { experiment_id: id, approved_by: "owner", spec_sha256: hex(`${id}-spec`, 64), approved_at: at(60) }
        : null,
      cancel_requested: plan.state === "cancelled",
      timelines,
      patches,
      agent_runs: runs,
      generated_cases: list.filter((c) => c.origin === "generated" || c.origin === "memory"),
      decision,
      artifacts: [
        ...patches.map((p) => file("patch", p.candidate_id, `${p.candidate_id}.patch`, p.size_bytes, p.sha256)),
        ...(decision ? [file("results", "results", "results.json", 48211, hex("results", 64))] : []),
      ],
      template: started
        ? {
            name: template,
            sandbox_id: "sample-id-template",
            mode: "fake",
            workdir: "/work",
            labels: ["template"],
            experiment_id: id,
            role: "template",
            created_at: at(68),
          }
        : null,
      checkpoint: started
        ? { checkpoint_id: checkpoint, source_sandbox: template, mode: "fake", tree_sha256: tree, created_at: at(110) }
        : null,
      connector_evidence: receipts,
      memory_matches: started
        ? [
            {
              record: earlier,
              score: 0.82,
              match_type: "structured",
              reason: "Same shop layout, and both involve a repeated request.",
            },
          ]
        : [],
      facts: started
        ? { template_git_head: commit, template_tree_before: tree, peak_live_sandboxes: 3, parallelism: plan.serial ? { peak_parallel_workers: 1, overlap_seconds: 0 } : { peak_parallel_workers: 2, overlap_seconds: 88.2 }, ...(decision && { template_tree_after: tree }) }
        : {},
      last_event_seq: events.length,
      error: plan.error ?? null,
    },
    comparison: { experiment_id: id, mode: "fake", objective, cases: list, results, decision },
    events,
    patches: Object.fromEntries(patches.map((p) => [`art_sample_${p.candidate_id}`, texts[p.candidate_id] ?? ""])),
  };
}

const rules: Record<InvariantId, string> = {
  stock_never_negative: "Final stock is zero or more.",
  sales_within_stock: "Confirmed quantity never exceeds the initial stock.",
  stock_reconciles: "Initial stock equals final stock plus confirmed quantity once recovery has settled.",
  idempotent_requests: "Each request_id has at most one confirmed order.",
  no_orphan_order: "Every confirmed order belongs to a request that was sent.",
  charges_match_orders: "Captured charges that were not voided match confirmed orders one to one by request_id.",
  responses_truthful: "Every 200 or 201 names an order that is confirmed in the database.",
};

interface Parts {
  timelines: Timeline[];
  patches: PatchArtifact[];
  runs: AgentRun[];
  results: CaseResult[];
  list: WorkloadCase[];
  decision: Decision | null;
  found: { id: string; broke: string[] }[];
  receipts: ExperimentView["connector_evidence"];
  started: boolean;
  finished: boolean;
}

function eventsOf(plan: Plan, id: string, parts: Parts): ForkcastEvent[] {
  const events: ForkcastEvent[] = [];
  const emit = (second: number, type: ForkcastEvent["type"], message: string, more: Partial<ForkcastEvent> = {}) =>
    events.push({
      schema_version: "1.1.0",
      seq: events.length + 1,
      experiment_id: id,
      type,
      timeline_id: null,
      candidate_id: null,
      message,
      data: {},
      mode: "fake",
      at: at(second),
      ...more,
    });
  const move = (second: number, state: ExperimentState, previous: ExperimentState, data = {}) =>
    emit(second, "experiment.state", `The experiment is now ${state.replaceAll("_", " ")}`, { data: { state, previous, ...data } });
  const become = (second: number, t: Timeline, state: CandidateState) =>
    emit(second, "timeline.state", `${t.candidate_id} is now ${state.replaceAll("_", " ")}`, {
      timeline_id: t.timeline_id,
      candidate_id: t.candidate_id,
      data: { state },
    });
  const fork = (second: number, t: Timeline) => {
    become(second - 0.2, t, "provisioning");
    emit(second, "sprite.forked", `Forked ${t.sandbox_name}`, {
      timeline_id: t.timeline_id,
      candidate_id: t.candidate_id,
      data: {
        sandbox_name: t.sandbox_name,
        sandbox_id: t.sandbox_id,
        source_sandbox: template,
        checkpoint_id: checkpoint,
        role: t.role,
      },
    });
    become(second + 0.1, t, t.role === "candidate" ? "implementing" : "verifying");
  };
  const { timelines, patches, runs, results, list, decision, found, receipts } = parts;

  emit(0, "experiment.created", "Experiment created");
  emit(2, "connector.completed", "Issue #7 was imported", { data: { ...receipts?.[0] } });
  emit(4, "plan.ready", "The plan is ready for approval", {
    data: { candidates: plan.hypotheses.map((h) => h.candidate_id) },
  });
  move(4, "approval_required", "draft");
  if (!parts.started) return events;
  emit(60, "plan.approved", "The owner approved the plan");
  move(60, "approved", "approval_required");
  move(66, "preparing", "approved");
  if (plan.state === "failed") {
    emit(108, "experiment.failed", plan.error ?? "");
    return events;
  }
  const box = { sandbox_name: template, sandbox_id: "sample-id-template" };
  emit(108, "template.ready", "The clean template is ready", { data: { ...box, tree_sha256: hex("template-tree", 64) } });
  emit(110, "checkpoint.created", "Checkpoint created", { data: { checkpoint_id: checkpoint, ...box } });
  move(110, "checkpointed", "preparing");
  move(111, "running", "checkpointed");
  const workers = timelines.filter((t) => t.role === "candidate");
  for (const t of timelines.filter((x) => x.role !== "evaluation")) become(111, t, "queued");
  const begin = (t: Timeline, second: number) =>
    emit(second, "worker.started", `fake is working on ${plan.hypotheses.find((h) => h.candidate_id === t.candidate_id)?.title}`, {
      timeline_id: t.timeline_id,
      candidate_id: t.candidate_id,
    });
  // Three computers may exist at once and one is the original, so a third fix waits its turn.
  const waits = workers[2];
  const first = workers.slice(0, 2);
  first.forEach((t, i) => fork(112 + i, t));
  for (const t of first) begin(t, 116);
  // Every test fork is new, so each gets the next number, and a timeline keeps the name of its last.
  let made = 0;
  patches.forEach((p, i) => {
    if (i === Math.min(2, patches.length - 1) && waits) {
      fork(212, waits);
      begin(waits, 213);
    }
    const ready = 116 + (runs[i]?.duration_seconds ?? 60);
    const reasons = p.validation?.reasons ?? [];
    const writer = workers.find((t) => t.candidate_id === p.candidate_id);
    if (writer && reasons.length === 0) become(ready, writer, "patch_ready");
    emit(ready, reasons.length ? "patch.rejected" : "patch.ready", reasons.length ? "The patch was refused" : "The patch was accepted for evaluation", {
      candidate_id: p.candidate_id,
      timeline_id: `tl_sample_${p.candidate_id}`,
      data: {
        patch_id: p.patch_id,
        sha256: p.sha256,
        changed_paths: p.changed_paths,
        lines_added: p.lines_added,
        lines_removed: p.lines_removed,
        reasons,
      },
    });
  });
  for (const t of workers) {
    const why = plan.lost?.[t.candidate_id ?? ""];
    if (why) emit(150, "timeline.state", `${t.candidate_id} is now error: ${why}`, {
      timeline_id: t.timeline_id,
      candidate_id: t.candidate_id,
      data: { state: "error", previous: "implementing" },
    });
  }
  if (results.length)
    move(264, "evaluating", "running");
  const testers = timelines.filter((t) => t.role !== "candidate");
  for (const phase of phases) {
    const mine = results.filter((r) => phase.includes(r.origin));
    const first = mine[0];
    if (!first) continue;
    const start = (Date.parse(first.started_at) - START) / 1000;
    if (phase[0] === "memory") {
      emit(start - 1, "memory.matched", "One earlier failure looks similar", { data: { failure_id: earlier.failure_id } });
      for (const c of list.filter((x) => phase.includes(x.origin)))
        emit(start - 0.8, "counterexample.proposed", c.title, {
          data: { case_id: c.case_id, origin: c.origin, rationale: c.rationale },
        });
    }
    for (const t of testers.filter((x) => mine.some((r) => r.timeline_id === x.timeline_id))) {
      if (t.role === "control") t.sandbox_name = `fcx-ctrl-sample-${phases.indexOf(phase) + 1}`;
      else t.sandbox_name = `fcx-eval-sample-${(made += 1)}`;
      fork(start - 0.5, t);
    }
    for (const r of mine)
      emit((Date.parse(r.started_at) - START) / 1000 + 0.6, "evaluation.case.completed", `${r.candidate_id}: ${r.case_id} ${r.verdict}`, {
        candidate_id: r.candidate_id,
        timeline_id: r.timeline_id,
        data: {
          result_id: r.result_id,
          case_id: r.case_id,
          origin: r.origin,
          trial: r.trial,
          verdict: r.verdict,
          broken_invariants: r.invariants.filter((i) => i.verdict === "fail").map((i) => i.invariant),
        },
      });
    if (phase[0] === "memory" && decision)
      for (const { id: caseId, broke } of found)
          emit(start + mine.length * 1.2, "counterexample.discovered", `${broke.join(", ")} passed every fixed case and fails ${caseId}`, {
            data: { case_id: caseId, origin: list.find((c) => c.case_id === caseId)?.origin, candidate_ids: broke },
          });
  }
  if (decision) {
    move(414, "deciding", "evaluating");
    for (const t of timelines) become(415, t, t.state ?? "queued");
    for (const s of decision.candidates)
      emit(416, s.qualified ? "candidate.qualified" : "candidate.rejected", s.qualified ? "Every required check passed" : (s.rejection_reasons?.[0] ?? ""), {
        candidate_id: s.candidate_id,
        timeline_id: `tl_sample_${s.candidate_id}`,
      });
    emit(416, "decision.ready", decision.explanation, { data: { outcome: decision.outcome } });
    emit(420, "cleanup.completed", "Temporary computers were removed");
    move(421, plan.state, "deciding");
  } else if (parts.finished) move(300, plan.state, "evaluating");
  return events;
}

const early = [cases.flash, cases.flashTwo, cases.steady, cases.double, cases.retry];

export const samples = {
  win: assemble({
    slug: "win",
    state: "completed",
    hypotheses: [atomic, lease],
    behaviours: { control: "race", "atomic-decrement": "strands", "leased-reservation": "correct" },
    outcome: {
      outcome: "recommended",
      recommended_candidate: "leased-reservation",
      recommended_patch_id: "pat_sample_leased-reservation",
      explanation:
        "The baseline fails 10 cases. 1 of 2 candidates passed every case. leased-reservation leads on p95_latency_ms. The generated case probe-d0e92d3f broke atomic-decrement after every fixed case passed.",
    },
  }),
  three: assemble({
    slug: "three",
    state: "completed",
    hypotheses: [atomic, lease, lock],
    behaviours: {
      control: "race",
      "atomic-decrement": "strands",
      "leased-reservation": "correct",
      "process-lock": "lock",
    },
    outcome: {
      outcome: "recommended",
      recommended_candidate: "leased-reservation",
      recommended_patch_id: "pat_sample_leased-reservation",
      explanation:
        "The baseline fails 10 cases. 1 of 3 candidates passed every case. leased-reservation is the only one left to recommend. The generated case probe-d0e92d3f broke atomic-decrement after every fixed case passed.",
    },
  }),
  single: assemble({
    slug: "single",
    state: "completed",
    serial: true,
    hypotheses: [lease],
    behaviours: { control: "race", "leased-reservation": "correct" },
    outcome: {
      outcome: "recommended",
      recommended_candidate: "leased-reservation",
      recommended_patch_id: "pat_sample_leased-reservation",
      explanation: "The baseline fails 10 cases. 1 of 1 candidates passed every case. leased-reservation is the only one left to recommend.",
    },
  }),
  mixed: assemble({
    slug: "mixed",
    state: "completed",
    hypotheses: [
      { ...atomic, title: "Take the stock in one conditional statement and give it back when the payment is refused" },
      { ...lock, title: "Serve one buyer at a time behind a lock that every process of the shop shares" },
      lease,
    ],
    behaviours: { control: "race", "leased-reservation": "correct" },
    refused: { "atomic-decrement": "It changed app/authoriser_client.py, which no fix may touch." },
    lost: { "process-lock": "The fork stopped answering while the fix was being written." },
    outcome: {
      outcome: "recommended",
      recommended_candidate: "leased-reservation",
      recommended_patch_id: "pat_sample_leased-reservation",
      explanation: "The baseline fails 10 cases. 1 of 3 candidates passed every case. leased-reservation is the only one left to recommend.",
    },
  }),
  "no-winner": assemble({
    slug: "no-winner",
    state: "completed",
    hypotheses: [atomic, lock],
    behaviours: { control: "race", "atomic-decrement": "strands", "process-lock": "lock" },
    outcome: {
      outcome: "no_winner",
      explanation: "Every candidate failed at least one hard gate, so none is recommended.",
    },
  }),
  tie: assemble({
    slug: "tie",
    state: "completed",
    secondary: [],
    hypotheses: [lease, atomic],
    behaviours: { control: "race", "leased-reservation": "correct", "atomic-decrement": "nearly" },
    outcome: {
      outcome: "tie",
      tied_candidates: ["leased-reservation", "atomic-decrement"],
      explanation:
        "The baseline fails 10 cases. 2 of 2 candidates passed every case. On p95_latency_ms leased-reservation, atomic-decrement are within 10%, which counts as a tie. No approved secondary metric separates them.",
    },
  }),
  inconclusive: assemble({
    slug: "inconclusive",
    state: "inconclusive",
    hypotheses: [atomic, lock],
    behaviours: { control: "race", "atomic-decrement": "infra", "process-lock": "lock" },
    cases: early,
    outcome: {
      outcome: "inconclusive",
      explanation: "No candidate qualified, and atomic-decrement could not be fully judged.",
      coverage_limits: ["atomic-decrement was not fully tested: the sandbox stopped answering."],
    },
  }),
  running: assemble({
    slug: "running",
    state: "evaluating",
    hypotheses: [atomic, lock],
    behaviours: { control: "race", "atomic-decrement": "strands", "process-lock": "lock" },
    cases: early,
    states: { control: "verifying", "atomic-decrement": "verifying", "process-lock": "implementing" },
    limit: { control: 5, "atomic-decrement": 2, "process-lock": 0 },
  }),
  approval: assemble({
    slug: "approval",
    state: "approval_required",
    hypotheses: [atomic, lock],
    behaviours: {},
    cases: early,
  }),
  cancelled: assemble({
    slug: "cancelled",
    state: "cancelled",
    hypotheses: [atomic, lock],
    behaviours: { control: "race" },
    cases: early,
    states: { control: "cancelled", "atomic-decrement": "cancelled", "process-lock": "cancelled" },
    limit: { control: 1, "atomic-decrement": 0, "process-lock": 0 },
  }),
  failed: assemble({
    slug: "failed",
    state: "failed",
    hypotheses: [atomic, lock],
    behaviours: {},
    cases: early,
    states: { control: "error", "atomic-decrement": "cancelled", "process-lock": "cancelled" },
    limit: { control: 0, "atomic-decrement": 0, "process-lock": 0 },
    error: "The unpatched shop did not start on the saved computer, so there was nothing to compare against.",
  }),
} satisfies Record<string, Sample>;

export type SampleName = keyof typeof samples;

export const toDemo = (sample: Sample): DemoReport => ({
  schema_version: "1.1.0",
  recorded_at: at(424),
  source_commit: hex("source", 40),
  is_replay: true,
  experiment: sample.view,
  comparison: sample.comparison,
  events: sample.events,
  patch_texts: (sample.view.patches ?? []).map((p) => ({
    patch_id: p.patch_id ?? "",
    candidate_id: p.candidate_id,
    sha256: p.sha256,
    text: texts[p.candidate_id] ?? "",
    redacted: false,
  })),
});
