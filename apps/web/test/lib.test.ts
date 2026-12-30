import { describe, expect, it } from "vitest";
import { createClient } from "@/api/client";
import type { CaseResult, Objective } from "@/api/types";
import { headlineOf } from "@/lib/decision";
import { parseDiff } from "@/lib/diff";
import { formatBytes, formatNumber, formatSeconds, formatSpan } from "@/lib/format";
import { gapScale } from "@/lib/gap";
import { buildGraph } from "@/lib/graph";
import { groupByCase, headlineCase, ledgerOf, outcomeOf, outcomesOf } from "@/lib/outcomes";
import { describeScenario } from "@/lib/words";
import { cases, samples } from "../fixtures/build";

const result = (more: Partial<CaseResult>): CaseResult => {
  const base = samples.win.comparison.results[0];
  if (!base) throw new Error("no sample result");
  return { ...base, ...more };
};

describe("outcomes", () => {
  it("maps the answers of the shop to plain outcomes", () => {
    expect(["201", "200", "409", "402", "503", "404", "timeout"].map(outcomeOf)).toEqual([
      "confirmed", "repeat", "sold_out", "declined", "error", "error", "silent",
    ]);
  });

  it("counts requests without a recorded answer instead of hiding them", () => {
    const found = outcomesOf(result({ requests_total: 5, status_counts: { "201": 1, "409": 2 } }));
    expect(found.map((o) => [o.kind, o.count])).toEqual([
      ["confirmed", 1], ["sold_out", 2], ["silent", 2],
    ]);
  });

  it("counts units, not orders, and never turns a missing value into zero", () => {
    const two = ledgerOf(result({ orders_committed: 3, final_stock: 0 }), cases.searched);
    expect(two).toMatchObject({ initial: 3, sold: 6, oversold: 3, unaccounted: -3 });
    const missing = ledgerOf(result({ orders_committed: null, final_stock: null }), cases.flash);
    expect(missing).toMatchObject({ sold: null, left: null, unaccounted: null, oversold: 0 });
  });

  it("leads with the case where the unpatched shop oversold the most", () => {
    const { cases: all, results } = samples.win.comparison;
    expect(headlineCase(all, results)).toEqual({ caseId: "flash-sale", trial: 1 });
    expect(headlineCase(all, [])).toBeNull();
  });

  it("keeps cases that have not run", () => {
    const rows = groupByCase(samples.running.comparison.cases, samples.running.comparison.results);
    expect(rows).toHaveLength(5);
    expect(rows[4]?.byCandidate.get("atomic-update")).toBeUndefined();
  });
});

describe("decision", () => {
  it("names a winner only when the decision does", () => {
    expect(headlineOf(samples.win.view)?.title).toBe("Recommended: Take the stock in one statement");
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
    const best = decision.candidates[0]?.metrics?.[0]?.value ?? 0;
    expect(scale?.even?.from).toBeCloseTo(best);
    expect(scale?.even?.to).toBeCloseTo(best * 1.1);
    expect(scale?.max).toBeGreaterThanOrEqual(best * 1.1);
  });
});

describe("graph", () => {
  it("draws only timelines the server reported", () => {
    expect(buildGraph(samples.approval.view, []).nodes.map((n) => n.kind)).toEqual(["issue", "saved"]);
    const { nodes, edges } = buildGraph(samples.win.view, samples.win.events);
    expect(nodes.filter((n) => n.timeline)).toHaveLength(samples.win.view.timelines?.length ?? 0);
    const ids = new Set(nodes.map((n) => n.id));
    expect(edges.every((e) => ids.has(e.source) && ids.has(e.target))).toBe(true);
  });

  it("forks tests from the saved computer, not from the agent's copy", () => {
    const { nodes, edges } = buildGraph(samples.win.view, samples.win.events);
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
    const { nodes, edges } = buildGraph(view, samples.win.events);
    expect(nodes.filter((n) => n.kind === "evaluation")).toHaveLength(9);
    expect(nodes.some((n) => n.title === "Clean copy 2 of 3")).toBe(true);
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
    expect(describeScenario(cases.searched.params)).toContain("8 buyers arrive in a shuffled order and each ask for 2 items. 3 are in stock.");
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
