import { describe, expect, it } from "vitest";
import { createClient } from "@/api/client";
import type { CaseResult, Objective } from "@/api/types";
import { boardOf } from "@/lib/board";
import { headlineOf } from "@/lib/decision";
import { parseDiff } from "@/lib/diff";
import { formatBytes, formatNumber, formatSeconds, formatSpan, plainText, shortName } from "@/lib/format";
import { gapScale } from "@/lib/gap";
import { buildGraph } from "@/lib/graph";
import { lanesOf } from "@/lib/lanes";
import { failuresOf, withNames } from "@/lib/names";
import { figureOf, groupByCase, headlineCase, ledgerOf, outcomeOf, outcomesOf } from "@/lib/outcomes";
import { isRehearsal, writerOf } from "@/lib/provenance";
import { framesOf, runSeconds, secondsInto, stopsOf } from "@/lib/replay";
import { speedOf } from "@/lib/speed";
import { caseName, describeScenario } from "@/lib/words";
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

  it("calls it a rehearsal when any patch or agent was a stand-in", () => {
    expect(isRehearsal(view)).toBe(true);
    expect(isRehearsal({ ...real, agent_runs: view.agent_runs })).toBe(true);
    expect(isRehearsal({ ...real, patches: view.patches })).toBe(true);
    expect(isRehearsal(real)).toBe(false);
  });

  it("credits an agent only when the patch says so", () => {
    expect(writerOf(view, "atomic-decrement")).toBe("Written by hand");
    expect(writerOf(real, "atomic-decrement")).toBe("Written by Claude Code");
    expect(writerOf(samples.approval.view, "atomic-decrement")).toBeNull();
  });
});

describe("the board", () => {
  const { view, comparison, events } = samples.win;

  it("stops a line where the fix broke and never stops the control", () => {
    const { lanes } = boardOf(view, comparison, null);
    expect(lanes.map((l) => l.stopped)).toEqual([null, "search", null]);
    expect(lanes[1]?.stages.map((s) => s.ran)).toEqual([7, 3, 0]);
    expect(lanes[0]?.stages.map((s) => s.failed)).toEqual([5, 2, 3]);
  });

  it("shows only what the events up to a moment had shown", () => {
    const at = (type: string) => events.slice(0, events.findIndex((e) => e.type === type) + 1);
    expect(boardOf(view, comparison, []).progress.results).toEqual([]);
    const forked = boardOf(view, comparison, at("sprite.forked"));
    expect(forked.lanes.map((l) => l.forked)).toEqual([false, true, false]);
    expect(forked.progress.decided).toBe(false);
    expect(boardOf(view, comparison, at("evaluation.case.completed")).progress.results).toHaveLength(1);
    const all = boardOf(view, comparison, events);
    expect(all.lanes).toEqual(boardOf(view, comparison, null).lanes);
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

  it("names the fix a found test broke, from the ids in the event", () => {
    const broke = frames.find((f) => f.scene.kind === "broke");
    expect(broke?.event.candidate_id).toBeNull();
    expect(broke?.scene).toMatchObject({ candidateId: "atomic-decrement", caseId: "probe-d0e92d3f" });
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

describe("graph", () => {
  it("draws only timelines the server reported", () => {
    const empty = buildGraph(samples.approval.view);
    expect(empty.nodes.map((n) => n.kind)).toEqual(["issue", "saved"]);
    expect(empty.height).toBeGreaterThan(0);
    const { nodes, edges } = buildGraph(samples.win.view);
    expect(nodes.filter((n) => n.timeline)).toHaveLength(samples.win.view.timelines?.length ?? 0);
    const ids = new Set(nodes.map((n) => n.id));
    expect(edges.every((e) => ids.has(e.source) && ids.has(e.target))).toBe(true);
  });

  it("forks tests from the saved computer, not from the agent's copy", () => {
    const { nodes, edges } = buildGraph(samples.win.view);
    for (const node of nodes.filter((n) => n.kind === "evaluation"))
      expect(edges.find((e) => e.target === node.id && e.kind === "fork")?.source).toBe("saved");
    expect(edges.filter((e) => e.kind === "patch")).toHaveLength(2);
  });

  it("does not put two nodes in one place", () => {
    const view = {
      ...samples.win.view,
      timelines: (samples.win.view.timelines ?? []).flatMap((t) =>
        t.role === "evaluation"
          ? [1, 2, 3].map((n) => ({ ...t, timeline_id: `${t.timeline_id}-${n}` }))
          : t,
      ),
    };
    const { nodes, edges } = buildGraph(view);
    expect(nodes.filter((n) => n.kind === "evaluation")).toHaveLength(6);
    expect(nodes.some((n) => n.title === "Clean fork 2 of 3")).toBe(true);
    expect(new Set(edges.map((e) => e.id)).size).toBe(edges.length);
    expect(new Set(nodes.map((n) => `${n.x},${n.y}`)).size).toBe(nodes.length);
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
      "20 buyers arrive at the same moment and each ask for 1 item. 1 is in stock. The shop runs as one process. The payment step holds its answers until 20 requests are waiting, so the overlap is deliberate.",
    );
    expect(describeScenario(cases.memory.params)).toContain("again after giving up on the first answer");
    expect(describeScenario(cases.crash.params)).toContain("3 buyers arrive at the same moment and each ask for 2 items. 5 are in stock.");
  });

  it("keeps the end of a long fork name", () => {
    expect(shortName("fcx-cand-sample-1")).toBe("fcx-cand-sample-1");
    expect(shortName("fcx-cand-exp-71c5189987bcb607-2")).toBe("fcx-cand-exp\u202689987bcb607-2");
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
    expect(calls.map((c) => new Headers(c.headers).get("x-forkcast-request"))).toEqual([null, "1", "1"]);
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
