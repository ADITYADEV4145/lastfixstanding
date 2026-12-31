import { describe, expect, it } from "vitest";
import { createClient } from "@/api/client";
import type { CaseResult, Objective } from "@/api/types";
import { allowanceOf } from "@/components/record/plan-view";
import { headlineOf } from "@/lib/decision";
import { parseDiff } from "@/lib/diff";
import { formatBytes, formatNumber, formatSeconds, formatSpan, opening, plainText, shortName, tidy } from "@/lib/format";
import { gapScale } from "@/lib/gap";
import { lanesOf } from "@/lib/lanes";
import { failuresOf, withNames } from "@/lib/names";
import { figureOf, groupByCase, headlineCase, ledgerOf, outcomeOf, outcomesOf } from "@/lib/outcomes";
import { isRehearsal, writerOf } from "@/lib/provenance";
import { framesOf, runSeconds, secondsInto, stopsOf } from "@/lib/replay";
import { countWords, runOf } from "@/lib/run";
import { sketchOf } from "@/lib/sketch";
import { eventWords, foldLog, foldWords } from "@/lib/log";
import { branchPath, fitDash, tallPlot, widePlot } from "@/lib/plot";
import { speedOf } from "@/lib/speed";
import { caseName, describeScenario, scenarioFacts, spell } from "@/lib/words";
import { cases, samples, toDemo } from "../fixtures/build";

const result = (more: Partial<CaseResult>): CaseResult => {
  const base = samples.win.comparison.results[0];
  if (!base) throw new Error("no sample result");
  return { ...base, ...more };
};

describe("outcomes", () => {
  it("maps the answers of the shop to plain outcomes", () => {
    expect(
      ["201", "200", "409", "402", "503", "404", "timeout", "disconnected", "other"].map(outcomeOf),
    ).toEqual([
      "confirmed", "repeat", "sold_out", "declined", "unavailable", "error", "gave_up", "cut_off",
      "silent",
    ]);
  });

  it("counts requests without a recorded answer instead of hiding them", () => {
    const found = outcomesOf(result({ requests_total: 5, status_counts: { "201": 1, "409": 2 } }));
    expect(found.map((o) => [o.kind, o.count])).toEqual([
      ["confirmed", 1], ["sold_out", 2], ["silent", 2],
    ]);
  });

  it("counts units, not orders, and never turns a missing value into zero", () => {
    const two = ledgerOf(result({ orders_committed: 3, final_stock: -1 }), cases.crash);
    expect(two).toMatchObject({ initial: 5, sold: 6, oversold: 1, lost: 0 });
    const missing = ledgerOf(result({ orders_committed: null, final_stock: null }), cases.flash);
    expect(missing).toMatchObject({ sold: null, left: null, lost: 0, oversold: 0 });
    expect(figureOf(result({ orders_committed: null }), cases.flash)).toBeNull();
  });

  it("puts the mistake in one figure", () => {
    const say = (more: Partial<CaseResult>, c: (typeof cases)[keyof typeof cases]) =>
      figureOf(result(more), c)?.text;
    expect(say({ orders_committed: 20, final_stock: -19 }, cases.flash)).toBe("Sold 20 of 1");
    expect(say({ orders_committed: 0, final_stock: 1 }, cases.crash)).toBe("Lost 4 of 5");
    expect(say({ orders_committed: 9, final_stock: 0 }, cases.double)).toBe("9 orders from 3 buyers");
    expect(figureOf(result({ orders_committed: 2, final_stock: 1 }), cases.crash)).toEqual({
      text: "Sold 4 of 5",
      bad: false,
    });
  });

  it("leads with the worst oversale for the stock there was, not the largest crowd", () => {
    const { cases: all, results } = samples.win.comparison;
    expect(headlineCase(all, results)).toEqual({ caseId: "flash-sale", trial: 1 });
    expect(headlineCase(all, [])).toBeNull();
  });

  it("keeps cases that have not run", () => {
    const rows = groupByCase(samples.running.comparison.cases, samples.running.comparison.results);
    expect(rows).toHaveLength(5);
    expect(rows[4]?.byCandidate.get("atomic-decrement")).toBeUndefined();
  });
});

describe("decision", () => {
  it("names a winner only when the decision does", () => {
    expect(headlineOf(samples.win.view)?.title).toBe("Recommended: Reserve with a time limit");
    expect(headlineOf({ ...samples.win.view, decision: null })).toBeNull();
    expect(headlineOf(samples["no-winner"].view)?.title).toBe("No winner");
    expect(headlineOf(samples.inconclusive.view)?.title).toBe("Inconclusive");
    expect(headlineOf(samples.tie.view)?.title).toMatch(/^Tie: .+ and .+/);
  });

  it("draws the noise band from the best qualified fix, not from a faster broken one", () => {
    const { decision } = samples.tie.view;
    if (!decision) throw new Error("no decision");
    const objective: Objective = samples.tie.comparison.objective;
    const scale = gapScale(objective, [decision.baseline, ...decision.candidates]);
    const best = Math.min(...decision.candidates.map((c) => c.metrics?.[0]?.value ?? Infinity));
    expect(scale?.even?.from).toBeCloseTo(best);
    expect(scale?.even?.to).toBeCloseTo(best * 1.1);
    expect(scale?.max).toBeGreaterThanOrEqual(best * 1.1);
  });
});

describe("names", () => {
  it("shortens what the search calls a test, and leaves planned names alone", () => {
    expect(caseName(cases.crash)).toBe("Crash during payment, 2 items each");
    expect(caseName(cases.memory)).toBe("Impatient buyers, 2 processes");
    expect(caseName(cases.flash)).toBe(cases.flash.title);
  });

  it("replaces whole ids and nothing else", () => {
    const { view, comparison } = samples.win;
    expect(withNames("leased-reservation: p95_latency_ms by trial 1, 2 ms", view, comparison)).toBe(
      "Fix B: p95 response time by trial 1, 2 ms",
    );
    expect(withNames("not-leased-reservation-x", view, comparison)).toBe("Not-leased-reservation-x");
    expect(withNames("probe-d0e92d3f broke atomic-decrement", view, comparison)).toBe(
      "\u201cCrash during payment, 2 items each\u201d broke fix A",
    );
  });

  it("reads failures from the results", () => {
    const [first, ...rest] = failuresOf("atomic-decrement", samples.win.comparison);
    expect(first).toMatchObject({ caseId: "probe-d0e92d3f", what: "stock went missing", failed: 3, ran: 3 });
    expect(rest).toHaveLength(1);
    expect(failuresOf("leased-reservation", samples.win.comparison)).toEqual([]);
  });
});

describe("who wrote it", () => {
  const { view } = samples.win;
  const real = {
    ...view,
    patches: view.patches?.map((p) => ({ ...p, origin: "coding_agent" as const })),
    agent_runs: view.agent_runs?.map((r) => ({ ...r, adapter: "claude-code" as const })),
  };

  it("calls it a rehearsal by the same three signs as the server", () => {
    expect(isRehearsal(view)).toBe(true);
    expect(isRehearsal({ ...real, agent_runs: view.agent_runs })).toBe(true);
    expect(isRehearsal({ ...real, patches: view.patches })).toBe(true);
    expect(isRehearsal(real)).toBe(false);
    const early = { ...real, patches: [], agent_runs: [] };
    expect(isRehearsal(early)).toBe(false);
    expect(isRehearsal({ ...early, spec: { ...view.spec, planner_model: "rehearsal, no model" } })).toBe(true);
    const replay = { experiment_id: "e", candidate_id: "c", patch_id: "p", patch_sha256: "0".repeat(64), origin: "test_only" as const };
    const hypotheses = view.spec.hypotheses.map((h) => ({ ...h, replay }));
    expect(isRehearsal({ ...early, spec: { ...early.spec, hypotheses } })).toBe(true);
  });

  it("credits an agent only when the patch says so", () => {
    expect(writerOf(view, "atomic-decrement")).toBe("Prepared in advance");
    expect(writerOf(real, "atomic-decrement")).toBe("Written by Claude Code");
    expect(writerOf(samples.approval.view, "atomic-decrement")).toBeNull();
    const replayed = { ...real, patches: real.patches?.map((p) => ({ ...p, origin: "replayed" as const })) };
    expect(writerOf(replayed, "atomic-decrement")).toBe("The champion's patch, from an earlier run");
    expect(isRehearsal(replayed)).toBe(false);
  });
});

describe("the run", () => {
  const { view, comparison, events } = samples.win;
  const whole = (name: keyof typeof samples) => {
    const { view: v, comparison: c, events: e } = samples[name];
    return runOf(v, c, e);
  };

  it("stops a line at the test that broke the fix and never stops the control", () => {
    const { lanes, columns } = runOf(view, comparison, events);
    expect(lanes.map((l) => l.stop)).toEqual([null, { index: 7, kind: "fail" }, null]);
    expect(columns[7]?.workload.case_id).toBe("probe-d0e92d3f");
    expect(lanes.map((l) => l.outcome?.title)).toEqual(["Fails 10 of 13", "Broke on test 8", "Recommended"]);
    expect(lanes[1]?.marks.map((m) => m.late).indexOf(true)).toBe(8);
  });

  it("shows only what the events up to a moment had shown", () => {
    const at = (type: string) => events.findIndex((e) => e.type === type) + 1;
    expect(runOf(view, comparison, events, 0).results).toEqual([]);
    const forked = runOf(view, comparison, events, at("sprite.forked"));
    expect(forked.lanes.map((l) => l.written)).toEqual([null, "lfx-cand-sample-1", null]);
    expect(forked.lanes.map((l) => l.forks.length)).toEqual([0, 0, 0]);
    expect(forked.decided).toBe(false);
    expect(runOf(view, comparison, events, at("evaluation.case.completed")).results).toHaveLength(1);
    expect(runOf(view, comparison, events, events.length).lanes).toEqual(runOf(view, comparison, events).lanes);
  });

  it("puts each fork at the test it was made for, and counts every one in the log", () => {
    const { lanes } = runOf(view, comparison, events);
    expect(lanes.map((l) => l.forks.map((f) => f.before))).toEqual([[0, 7, 10], [0, 7], [0, 7, 10]]);
    const named = events.filter((e) => e.type === "sprite.forked").map((e) => e.data?.sandbox_name);
    const drawn = lanes.flatMap((l) => [...(l.written ? [l.written] : []), ...l.forks.map((f) => f.name)]);
    expect(drawn.sort()).toEqual([...named].sort());
  });

  it("takes the order of the tests from the log", () => {
    const swapped = events.map((e) =>
      e.data?.case_id === "flash-sale" ? { ...e, seq: e.seq + 500 } : e,
    );
    expect(runOf(view, comparison, swapped).columns[0]?.workload.case_id).toBe("flash-sale-two-workers");
  });

  it("does not call a test that could not run a failure", () => {
    const { lanes } = whole("inconclusive");
    expect(lanes[1]?.stop?.kind).toBe("unsure");
    expect(lanes[1]?.outcome).toMatchObject({ title: "Could not be tested", detail: "5 could not run" });
    expect(countWords(lanes[1]?.marks ?? [])).toBe("5 could not run");
  });

  it("tells a refused patch, a lost fork and a cancelled one apart", () => {
    const mixed = whole("mixed").lanes;
    expect(mixed.map((l) => l.writing)).toEqual(["none", "refused", "error", "done"]);
    expect(mixed.map((l) => l.forks.length)).toEqual([3, 0, 0, 3]);
    expect(mixed.map((l) => l.outcome?.title)).toEqual(["Fails 10 of 13", "Refused", "Stopped by an error", "Recommended"]);
    expect(whole("cancelled").lanes.slice(1).map((l) => [l.writing, l.outcome?.title])).toEqual([
      ["cancelled", "Cancelled"], ["cancelled", "Cancelled"],
    ]);
  });

  it("says how far a running experiment is without a result it does not have", () => {
    const { lanes, decided } = whole("running");
    expect(decided).toBe(false);
    expect(lanes.map((l) => l.outcome?.title)).toEqual(["Fails 5 of 5", "Being tested", "Being written"]);
    expect(whole("approval").lanes.every((l) => l.forks.length === 0 && l.written === null)).toBe(true);
  });

  it("draws the small version of the same run in the list", () => {
    expect(sketchOf(view).map((s) => [s.lane.tag, s.end, s.tested])).toEqual([["A", "broke", 7 / 13], ["B", "through", 1]]);
    expect(sketchOf(samples.mixed.view).map((s) => s.end)).toEqual(["refused", "unsure", "through"]);
    expect(sketchOf(samples.approval.view).every((s) => s.written === 0)).toBe(true);
  });
});

describe("the drawing", () => {
  it.each(["single", "win", "three", "mixed", "running", "approval"] as const)("keeps everything apart: %s", (name) => {
    const { view, comparison, events } = samples[name];
    const run = runOf(view, comparison, events);
    for (const width of [1080, 1216, 1280]) {
      const plot = widePlot(run, width, false);
      expect(plot.lanes).toHaveLength(run.lanes.length);
      for (const { write, test } of plot.lanes) {
        expect(plot.label + 60).toBeLessThan(write.patch);
        expect(write.patch).toBeLessThan(test.leave);
        expect(test.leave).toBeLessThan(test.ring);
      }
      const marks = [...plot.marks];
      expect(marks).toEqual([...marks].sort((a, b) => a - b));
      expect((marks.at(-1) ?? 0) + plot.pitch / 2).toBeLessThanOrEqual(plot.end + 1);
    }
    const tall = tallPlot(run, 30);
    expect(tall.text).toBeLessThan(190);
    expect(tall.marks.every((m, i) => i === 0 || m - (tall.marks[i - 1] ?? 0) >= 44)).toBe(true);
  });

  it("knows the length of its lines, so that they grow to the right place", () => {
    const { length, until } = branchPath(22.5, 100.5, 160.5, 400);
    expect(until(400)).toBeCloseTo(length);
    expect(length).toBeCloseTo(Math.PI * 14 + (160.5 - 22.5 - 28) + (400 - 114.5));
  });

  it("starts and ends a dashed line with a dash", () => {
    for (const long of [18, 19, 47, 300]) {
      const [dash = 0, gap = 0] = (fitDash("8 3", long) ?? "").split(" ").map(Number);
      const over = (long + gap) / (dash + gap);
      expect(over).toBeCloseTo(Math.round(over), 1);
    }
    expect(fitDash(undefined, 50)).toBeUndefined();
  });
});

describe("the log", () => {
  const { view, comparison, events } = samples.win;

  it("folds results and loses none", () => {
    const entries = foldLog(events);
    const seqs = entries.flatMap((e) => (e.kind === "event" ? [e.event.seq] : e.events.map((x) => x.seq)));
    expect(seqs).toEqual(events.map((e) => e.seq));
    const first = entries.find((e) => e.kind === "results");
    expect(first?.kind === "results" && foldWords(first)).toBe("63 results from planned tests, 15 failed");
  });

  it("says states in words", () => {
    const waiting = events.find((e) => e.data?.state === "approval_required");
    expect(waiting && eventWords(waiting, view, comparison)).toBe("Waiting for approval");
    const found = events.find((e) => e.type === "counterexample.discovered");
    expect(found && eventWords(found, view, comparison)).toContain("Fix A passed every fixed case");
  });
});

describe("the replay", () => {
  const report = toDemo(samples.win);
  const frames = framesOf(report);

  it("has every recorded event once, in the recorded order", () => {
    expect(frames.map((f) => f.event)).toEqual(report.events);
  });

  it("tells the story in order and fits in a short film", () => {
    expect(stopsOf(frames).map((i) => frames[i]?.scene.kind)).toEqual([
      "bug", "plan", "saved", "forks", "writing", "patch", "patch", "planned", "search", "broke",
      "heldout", "decision",
    ]);
    const seconds = frames.reduce((n, f) => n + f.hold, 0) / 1000;
    expect(seconds).toBeGreaterThan(30);
    expect(seconds).toBeLessThan(75);
  });

  it("does not go back to an old scene when a third fix is forked late", () => {
    const { events } = samples.three;
    const kinds = (type: string) => events.flatMap((e, i) => (e.type === type ? [i] : []));
    expect(kinds("sprite.forked")[2]).toBeGreaterThan(kinds("patch.ready")[0] ?? Infinity);
    const late = framesOf(toDemo(samples.three));
    const chapters = stopsOf(late).map((i) => late[i]?.scene.chapter);
    expect(chapters).toEqual([
      "bug", "plan", "saved", "forks", "patches", "patches", "patches", "patches", "planned",
      "search", "search", "heldout", "decision",
    ]);
  });

  it("switches to the break with the first result that shows it", () => {
    const at = frames.findIndex((f) => f.scene.kind === "broke");
    const { event, scene } = frames[at] ?? {};
    expect(event?.type).toBe("evaluation.case.completed");
    expect(event?.data).toMatchObject({ verdict: "fail", case_id: "probe-d0e92d3f" });
    expect(scene).toMatchObject({ candidateId: "atomic-decrement", caseId: "probe-d0e92d3f", trial: 1 });
    const before = frames.slice(0, at).map((f) => f.event.data);
    expect(before.some((d) => d?.origin === "generated" && d.verdict === "fail" && d.case_id === "probe-d0e92d3f" && String(d.result_id).includes("atomic"))).toBe(false);
  });

  it("has no scene for something that did not happen", () => {
    const kinds = new Set(framesOf(toDemo(samples.tie)).map((f) => f.scene.kind));
    expect(kinds.has("broke")).toBe(false);
    const short = new Set(framesOf(toDemo(samples.inconclusive)).map((f) => f.scene.kind));
    expect(short.has("search")).toBe(false);
    expect(short.has("heldout")).toBe(false);
  });

  it("keeps the true time, counted from the start of the work", () => {
    expect(runSeconds(report.events)).toBe(355);
    const approved = report.events.find((e) => e.type === "plan.approved");
    expect(approved && secondsInto(report.events, approved)).toBeNull();
  });
});

describe("response times", () => {
  it("keeps every value and compares trials, not averages", () => {
    const { comparison, view } = samples.tie;
    const speed = speedOf(comparison, lanesOf(view));
    expect(speed?.rows).toHaveLength(3);
    expect(speed?.rows.every((r) => r.trials.length === 3 && r.trials.every((t) => t.values.length === 40))).toBe(true);
    expect(speed?.overlaps).toEqual([["A", "B"]]);
    expect(speedOf(samples.approval.comparison, lanesOf(samples.approval.view))).toBeNull();
  });
});

describe("diff", () => {
  it("reads files, new files, deletions and lines that look like headers", () => {
    const files = parseDiff(
      [
        "diff --git a/one.py b/one.py", "index 1..2 100644", "--- a/one.py", "+++ b/one.py",
        "@@ -1,2 +1,2 @@ def f():", "--- not a header", "+++ still not a header", " same",
        "diff --git a/new.py b/new.py", "new file mode 100644", "--- /dev/null", "+++ b/new.py",
        "@@ -0,0 +1 @@", "+hello", "\\ No newline at end of file",
        "diff --git a/old.py b/old.py", "--- a/old.py", "+++ /dev/null", "@@ -1 +0,0 @@", "-bye", "",
      ].join("\n"),
    );
    expect(files.map((f) => [f.path, f.added, f.removed])).toEqual([
      ["one.py", 1, 1], ["new.py", 1, 0], ["old.py", 0, 1],
    ]);
    expect(files[0]?.hunks[0]?.lines.map((l) => l.text)).toEqual([
      "-- not a header", "++ still not a header", "same",
    ]);
    expect(files[1]?.hunks[0]?.lines.at(-1)?.kind).toBe("note");
  });

  it("finds nothing in text that is not a diff", () => {
    expect(parseDiff("hello\nworld")).toEqual([]);
  });
});

describe("words and numbers", () => {
  it("says what a scenario does", () => {
    expect(describeScenario(cases.flash.params)).toBe(
      "Twenty buyers ask for the last item at the same moment. Payment waits until all 20 are in line, so the collision is planned, not luck.",
    );
    expect(scenarioFacts(cases.flash.params)).toBe("20 buyers, 1 in stock, 1 process");
    expect(describeScenario(cases.memory.params)).toContain("Each gives up on the first answer and asks again.");
    expect(describeScenario(cases.crash.params)).toContain("Three buyers ask for two items each at the same moment.");
    expect(describeScenario({ ...cases.flash.params, auth_hold_for: 0, auth_decline_first: 1 })).toContain("The first payment is declined.");
    expect(describeScenario({ ...cases.flash.params, auth_hold_for: 0, auth_error_first: 2 })).toContain("The first two payments fail with an error.");
    expect([0, 13, 20, 35, 120].map(spell)).toEqual(["no", "thirteen", "twenty", "thirty-five", "120"]);
  });

  it("puts right how the evaluator writes numbers, and nothing else", () => {
    expect(tidy("final stock -19")).toBe("final stock \u221219");
    expect(tidy("1 orders, 1 live charges")).toBe("1 order, 1 live charge");
    expect(tidy("21 orders, x-1, 0.1 orders")).toBe("21 orders, x-1, 0.1 orders");
  });

  it("quotes whole sentences", () => {
    expect(opening("One. Two is longer. Three.", 12)).toBe("One.");
    expect(opening("One. Two.\n\nThree.", 50)).toBe("One. Two.");
    expect(opening("A first sentence that is long. Two.", 5)).toBe("A first sentence that is long.");
  });

  it("keeps the end of a long fork name", () => {
    expect(shortName("lfx-cand-sample-1")).toBe("lfx-cand-sample-1");
    expect(shortName("lfx-cand-exp-71c5189987bcb607-2")).toBe("lfx-cand-exp\u202689987bcb607-2");
  });

  it("drops Markdown marks and keeps the words", () => {
    expect(plainText("## What\n**20** sold, 2 ** 3")).toBe("What\n20 sold, 2 ** 3");
  });

  it("never prints a missing number as zero", () => {
    expect(formatNumber(null, "ms")).toBe("not measured");
    expect(formatNumber(0, "ms")).toBe("0 ms");
    expect(formatNumber(34.7, "ms")).toBe("34.7 ms");
    expect(formatNumber(1234.5)).toBe("1,235");
    expect(formatSpan("2026-12-30T10:00:00Z", null)).toBe("not measured");
    expect(formatSeconds(300)).toBe("5 min");
    expect(formatSeconds(74)).toBe("1 min 14 s");
    expect(formatSeconds(119.7)).toBe("2 min");
    expect(formatBytes(1536)).toBe("1.5 KB");
  });
});

describe("client", () => {
  const answer = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

  it("sends the request header only when something changes", async () => {
    const calls: RequestInit[] = [];
    const client = createClient(async (_, init) => {
      calls.push(init ?? {});
      return answer({ owner: true });
    });
    await client.session();
    await client.signIn("a long passphrase");
    await client.signOut();
    expect(calls.map((c) => new Headers(c.headers).get("x-lastfix-request"))).toEqual([null, "1", "1"]);
    expect(calls.every((c) => c.credentials === "same-origin")).toBe(true);
  });

  it("keeps the message of the server and tells offline from refused", async () => {
    const refused = createClient(async () => answer({ code: "stale_plan", message: "The plan changed." }, 409));
    await expect(refused.digest("exp_1")).rejects.toMatchObject({ status: 409, message: "The plan changed." });
    const offline = createClient(async () => Promise.reject(new TypeError("Failed to fetch")));
    await expect(offline.session()).rejects.toMatchObject({ offline: true });
    const strange = createClient(async () => new Response("<html>", { status: 502 }));
    await expect(strange.session()).rejects.toMatchObject({ status: 502, code: "http" });
  });
});

describe("what approval allows", () => {
  it("promises a coding agent only when one will run", () => {
    const { approval } = samples;
    const rehearsed = { ...approval.view, spec: { ...approval.view.spec, planner_model: "rehearsal" } };
    const real = { ...approval.view, spec: { ...approval.view.spec, planner_model: "some-model" } };
    expect(allowanceOf(real).join(" ")).toContain("Let a coding agent write");
    expect(allowanceOf(rehearsed).join(" ")).toContain("No coding agent runs");
    expect(allowanceOf(rehearsed).join(" ")).not.toContain("Let a coding agent");
  });
});
