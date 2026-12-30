import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { Story } from "@/components/home";
import { DecisionBlock } from "@/components/record/comparison";
import { Record } from "@/components/record/record";
import { RecordedBar } from "@/components/recorded-bar";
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
    <Record base="/evidence" view={view} comparison={comparison} events={events} owner={owner} />,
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
    expect(lane(html, "atomic-update")).toContain("Sold 1 of 1");
    expect(lane(html, "atomic-update")).toContain("19 sold out");
  });

  it("shows the counterexample only when the decision has one", () => {
    const won = text(renderToStaticMarkup(<Story report={toDemo(samples.win)} />));
    expect(won).toContain("It found one: orders of two against a stock of three");
    const tied = text(renderToStaticMarkup(<Story report={toDemo(samples.tie)} />));
    expect(tied).not.toContain("went looking for a way to break");
  });

  it("says when and where the recording was made", () => {
    const report = toDemo(samples.win);
    expect(text(renderToStaticMarkup(<RecordedBar report={report} />))).toMatch(
      /Recorded run 30 December 2026, 09:07 UTC Test double/,
    );
    report.experiment = {
      ...report.experiment,
      spec: { ...report.experiment.spec, mode: "sprites" },
    };
    expect(renderToStaticMarkup(<RecordedBar report={report} />)).toContain("Real Fly.io Sprites");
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
    const control = html.slice(html.indexOf('data-lane="control"'), html.indexOf('data-lane="atomic-update"'));
    expect(control.match(/class="arrive"/g)).toHaveLength(20);
    expect(control.match(/class="spill"/g)).toHaveLength(20);
  });

  it("says what was not measured", () => {
    const html = show("inconclusive", "replay", { caseId: "flash-sale" });
    const broken = lane(html, "atomic-update");
    expect(broken).toContain("Not measured");
    expect(broken).toContain("Could not run");
    expect(broken).not.toMatch(/Sold \d/);
  });

  it("names the counterexample and what it broke", () => {
    const page = text(show("win", "replay", { caseId: "bulk-order-two-workers" }));
    expect(page).toContain("Counterexample: it broke B");
    expect(page).toContain("Searched.");
  });

  it("does not hide results whose case is not described", () => {
    const { view, comparison } = samples.win;
    query = "tab=replay";
    const cut = { ...comparison, cases: comparison.cases.filter((c) => c.origin !== "heldout") };
    const html = renderToStaticMarkup(
      <Record base="/e" view={view} comparison={cut} events={[]} owner />,
    );
    expect(text(html)).toContain("9 more results cannot be replayed");
    expect(text(html)).toContain("heldout-three-left");
  });

  it("says that nothing has run before anything has", () => {
    expect(text(show("approval", "replay"))).toContain("Nothing has been tested yet");
    expect(text(show("running", "replay", { caseId: "steady-sale" }))).toContain("Waiting for this case");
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

  it("does not pretend to have the patch text in the public copy", () => {
    expect(text(show("win", "comparison"))).toContain("not its text");
    expect(show("win", "comparison", { owner: true })).toContain("Download atomic-update.patch");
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
