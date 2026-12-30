import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { Story } from "@/components/home";
import { DecisionBlock } from "@/components/record/comparison";
import { Record } from "@/components/record/record";
import { RehearsalLabel, RunBar } from "@/components/run-bar";
import { RunStage } from "@/components/stage/run-stage";
import { sceneOf } from "@/components/stage/scenes";
import { REHEARSAL, REHEARSAL_SHORT } from "@/lib/provenance";
import { framesOf, stopsOf } from "@/lib/replay";
import { runOf } from "@/lib/run";
import type { Tab } from "@/lib/tabs";
import { type SampleName, samples, toDemo } from "../fixtures/build";

let query = "";
vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: () => {}, push: () => {} }),
  useSearchParams: () => new URLSearchParams(query),
  usePathname: () => "/evidence",
}));

const text = (html: string) =>
  html
    .replace(/<[^>]+>/g, " ")
    .replace(/&#x27;|&apos;/g, "'")
    .replace(/&quot;/g, '"')
    .replace(/\s+/g, " ")
    .replace(/ ([.,)])/g, "$1");

function show(name: SampleName, tab: Tab, { owner = false, caseId = "" } = {}) {
  query = new URLSearchParams({ tab, ...(caseId && { case: caseId }) }).toString();
  const { view, comparison, events } = samples[name];
  return renderToStaticMarkup(
    <Record
      base="/evidence"
      view={view}
      comparison={comparison}
      events={events}
      owner={owner}
      patchTexts={owner ? [] : toDemo(samples[name]).patch_texts}
    />,
  );
}

const lane = (html: string, id: string) => {
  const from = html.indexOf(`data-lane="${id}"`);
  if (from < 0) throw new Error(`no lane ${id}`);
  return text(html.slice(from, html.indexOf("</article>", from)));
};

describe("public page", () => {
  it("shows the oversale and the fix side by side", () => {
    const html = renderToStaticMarkup(<Story report={toDemo(samples.win)} />);
    expect(lane(html, "control")).toContain("Sold 20 of 1");
    expect(lane(html, "control")).toContain("19 sold that did not exist");
    expect(lane(html, "leased-reservation")).toContain("Sold 1 of 1");
    expect(lane(html, "leased-reservation")).toContain("19 sold out");
  });

  it("shows the counterexample only when the decision has one", () => {
    const won = text(renderToStaticMarkup(<Story report={toDemo(samples.win)} />));
    expect(won).toContain("Fix A passed all 7 planned tests. Then the shop crashed.");
    expect(won).toContain("Lost 4 of 5");
    const tied = text(renderToStaticMarkup(<Story report={toDemo(samples.tie)} />));
    expect(tied).not.toContain("Then the shop crashed");
  });

  it("says when and where the recording was made", () => {
    const { experiment, recorded_at } = toDemo(samples.win);
    const bar = (mode: "fake" | "local" | "sprites") =>
      text(
        renderToStaticMarkup(
          <RunBar
            view={{ ...experiment, spec: { ...experiment.spec, mode } }}
            recordedAt={recorded_at}
          />,
        ),
      );
    expect(bar("fake")).toMatch(/Recorded run 30 December 2026, 09:07 UTC Test double/);
    expect(bar("sprites")).toContain("Ran on Fly.io Sprites");
    expect(bar("local")).toContain("Ran in local copies on one machine");
    expect(bar("local")).not.toContain("Sprite");
  });

  it("labels a rehearsal on public and owner pages, and only a rehearsal", () => {
    const { view } = samples.win;
    expect(REHEARSAL).toBe("Rehearsal: these fixes were prepared in advance, not written during this run.");
    expect(REHEARSAL_SHORT).toBe("Rehearsal: fixes prepared in advance");
    const real = {
      ...view,
      patches: view.patches?.map((p) => ({ ...p, origin: "coding_agent" as const })),
      agent_runs: view.agent_runs?.map((r) => ({ ...r, adapter: "claude-code" as const })),
    };
    expect(renderToStaticMarkup(<RunBar view={view} recordedAt="" />)).toContain(REHEARSAL);
    expect(renderToStaticMarkup(<RehearsalLabel view={view} />)).toContain(REHEARSAL_SHORT);
    expect(renderToStaticMarkup(<RunBar view={real} recordedAt="" />)).not.toContain("Rehearsal");
    expect(renderToStaticMarkup(<RehearsalLabel view={real} />)).toBe("");
    const page = text(
      renderToStaticMarkup(<Story report={{ ...toDemo(samples.win), experiment: real }} />),
    );
    expect(page).toContain("Written by Claude Code");
    expect(page).not.toMatch(/by hand/i);
  });

  it("never says Sprite about a local run", () => {
    const report = structuredClone(toDemo(samples.win));
    report.experiment.spec.mode = "local";
    expect(text(renderToStaticMarkup(<Story report={report} />))).not.toMatch(/\bSprites?\b/);
    for (const { scene } of framesOf(report))
      expect(
        text(renderToStaticMarkup(<>{Object.values(sceneOf(report, scene, runOf(report.experiment, report.comparison, report.events, 0)))}</>)),
      ).not.toMatch(/\bSprites?\b/);
  });

  it("claims isolation from the agents only where there was one", () => {
    const report = structuredClone(toDemo(samples.win));
    report.experiment.patches = report.experiment.patches?.map((p) => ({ ...p, origin: "coding_agent" as const }));
    report.experiment.agent_runs = report.experiment.agent_runs?.map((r) => ({ ...r, adapter: "claude-code" as const }));
    const told = (mode: "local" | "sprites") => {
      report.experiment.spec.mode = mode;
      const scenes = framesOf(report).map(({ scene }) =>
        renderToStaticMarkup(<>{Object.values(sceneOf(report, scene, runOf(report.experiment, report.comparison, report.events)))}</>),
      );
      query = "tab=multiverse";
      return text([renderToStaticMarkup(<Story report={report} />), ...scenes].join(" "));
    };
    expect(told("local")).not.toMatch(/never (had|sees|saw|shown)/i);
    expect(told("local")).toContain("local copies are not isolated from each other");
    expect(told("sprites")).toContain("The agents never had the evaluator or its tests.");
  });

  it("does not say that the search aims at a fix, or that anyone wrote by hand", () => {
    for (const name of ["win", "three", "no-winner"] as const) {
      const report = toDemo(samples[name]);
      const page = text(renderToStaticMarkup(<Story report={report} />));
      const scenes = framesOf(report).map(({ scene }) =>
        text(renderToStaticMarkup(<>{Object.values(sceneOf(report, scene, runOf(report.experiment, report.comparison, report.events)))}</>)),
      );
      for (const copy of [page, ...scenes]) expect(copy).not.toMatch(/by hand|went looking|looks for a way|try(ing)? to break/i);
    }
  });

  it("ranks nobody on speed after fewer than three trials", () => {
    const { view, comparison, events } = structuredClone(samples.tie);
    view.spec.trials = 1;
    comparison.results = comparison.results.filter((r) => r.trial === 1);
    query = "tab=comparison";
    const page = text(renderToStaticMarkup(<Record base="/e" view={view} comparison={comparison} events={events} owner={false} />));
    expect(page).toContain("too few to say which fix is faster");
    expect(page).toContain("No ranking is shown.");
    expect(page).not.toMatch(/lowest p95|count as even/);
  });

  it("says what happened before anything is pressed", () => {
    const page = text(renderToStaticMarkup(<RunStage report={toDemo(samples.win)} />));
    expect(page).toContain("The shop had 1 item. It sold 20.");
    expect(page).toContain("Play the run");
    expect(page).toContain("The run took 5 min 55 s.");
  });

  it("offers a visitor nothing that needs the owner", () => {
    const pages = [
      renderToStaticMarkup(<Story report={toDemo(samples.win)} />),
      ...(["replay", "multiverse", "comparison", "plan", "log"] as const).map((t) => show("win", t)),
    ];
    for (const page of pages) {
      expect(page).not.toContain("/api/");
      expect(text(page)).not.toMatch(/\b(Start the experiment|Approve this plan|Cancel the|Export to)\b/);
    }
  });
});

describe("replay", () => {
  it("draws one mark for each request", () => {
    const html = show("win", "replay", { caseId: "flash-sale" });
    const control = html.slice(html.indexOf('data-lane="control"'), html.indexOf('data-lane="atomic-decrement"'));
    expect(control.match(/class="arrive"/g)).toHaveLength(20);
    expect(control.match(/class="spill"/g)).toHaveLength(20);
  });

  it("says what was not measured", () => {
    const html = show("inconclusive", "replay", { caseId: "flash-sale" });
    const broken = lane(html, "atomic-decrement");
    expect(broken).toContain("Not measured");
    expect(broken).toContain("Could not run");
    expect(broken).not.toMatch(/Sold \d/);
  });

  it("names the counterexample and what it broke", () => {
    const page = text(show("win", "replay", { caseId: "probe-d0e92d3f" }));
    expect(page).toContain("Counterexample: this test was not in the plan, and it broke fix A");
    expect(page).toContain("Searched.");
  });

  it("does not hide results whose case is not described", () => {
    const { view, comparison } = samples.win;
    query = "tab=replay";
    const cut = { ...comparison, cases: comparison.cases.filter((c) => c.origin !== "heldout") };
    const html = renderToStaticMarkup(
      <Record base="/e" view={view} comparison={cut} events={[]} owner />,
    );
    expect(text(html)).toContain("18 more results cannot be replayed");
    expect(text(html)).toContain("heldout-crowd-three-workers");
  });

  it("says that nothing has run before anything has", () => {
    expect(text(show("approval", "replay"))).toContain("Nothing has been tested yet");
    expect(text(show("running", "replay", { caseId: "steady-sale" }))).toContain("Waiting for this test");
  });
});

describe("result", () => {
  it("recommends only what the decision recommends", () => {
    const { view } = samples.win;
    expect(text(renderToStaticMarkup(<DecisionBlock view={view} />))).toContain("Recommended:");
    const without = { ...view, decision: null };
    expect(renderToStaticMarkup(<DecisionBlock view={without} />)).toBe("");
    for (const name of ["no-winner", "tie", "inconclusive", "running"] as const)
      expect(text(show(name, "comparison"))).not.toContain("Recommended");
  });

  it("flags small samples and lists reasons", () => {
    const page = text(show("inconclusive", "comparison"));
    expect(page).toContain("Not measured");
    expect(page).toContain("The sandbox stopped answering, so the required checks never ran.");
  });

  it("shows visitors the real diff, and says so when the text is missing", () => {
    const page = show("win", "comparison");
    expect(text(page)).toContain("order_id = store.reserve(conn, body)");
    expect(page).toContain("Download leased-reservation.patch");
    expect(page).not.toContain("/api/");
    const { view, comparison } = samples.win;
    query = "tab=comparison";
    const without = renderToStaticMarkup(
      <Record base="/e" view={view} comparison={comparison} events={[]} owner={false} />,
    );
    expect(text(without)).toContain("The text of this patch is not in the record");
    expect(show("win", "comparison", { owner: true })).toContain("Download leased-reservation.patch");
  });

  it("shows receipts, remembered failures and the check of the original to the owner too", () => {
    const page = text(show("win", "log", { owner: true }));
    expect(page).toContain("issues.get");
    expect(page).toContain("The real service was not called");
    expect(page).toContain("A retry sent after the buyer gave up");
    expect(page).toContain("No. Its files had the same fingerprint before and after");
    expect(page).toContain("Yes, up to 2 at once");
  });
});

describe("every scene of every replay", () => {
  it.each(["win", "three", "no-winner", "tie", "inconclusive"] as const)("%s", (name) => {
    const report = toDemo(samples[name]);
    const frames = framesOf(report);
    for (const stop of stopsOf(frames)) {
      const scene = frames[stop]?.scene;
      if (!scene) continue;
      const { said, shown } = sceneOf(report, scene, runOf(report.experiment, report.comparison, report.events));
      const copy = text(renderToStaticMarkup(<>{[<p key="a">{said}</p>, <p key="b">{shown}</p>]}</>));
      expect(copy.length, scene.id).toBeGreaterThan(30);
      expect(copy).not.toMatch(/\u2014|undefined|null|NaN|\[object/);
    }
  });
});

describe("every screen in every state", () => {
  const names = Object.keys(samples) as SampleName[];
  const tabs = ["replay", "multiverse", "comparison", "plan", "log"] as const;
  it.each(names.flatMap((n) => tabs.map((t) => [n, t] as const)))("%s, %s", (name, tab) => {
    const html = show(name, tab, { owner: true });
    const copy = text(html);
    expect(copy).not.toMatch(/\u2014|undefined|NaN|\[object/);
    const ids = [...html.matchAll(/ id="([^"]+)"/g)].map((m) => m[1]);
    expect(new Set(ids).size).toBe(ids.length);
    for (const [, id] of html.matchAll(/aria-labelledby="([^"]+)"/g)) expect(ids).toContain(id);
    for (const [, inner] of html.matchAll(/<(?:button|a)\b[^>]*>([\s\S]*?)<\/(?:button|a)>/g))
      expect(text(inner ?? "").trim()).not.toBe("");
  });
});
