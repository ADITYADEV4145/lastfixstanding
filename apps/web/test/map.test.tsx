import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { Multiverse } from "@/components/record/multiverse";
import { applyEvent } from "@/hooks/use-experiment";
import { type SampleName, samples } from "../fixtures/build";

let roomy = true;
vi.mock("@/hooks/use-media", () => ({ useMedia: (query: string) => roomy && !query.includes("max-height") }));

const draw = (name: SampleName) => {
  const { view, comparison, events } = samples[name];
  return renderToStaticMarkup(
    <Multiverse view={view} comparison={comparison} events={events} href={(id) => `/evidence?case=${id}`} />,
  );
};
const text = (html: string) => html.replace(/<[^>]+>/g, " ").replace(/&#x27;/g, "'").replace(/\s+/g, " ");

describe.each([["wide", true], ["upright", false]] as const)("the drawing, %s", (layout, wide) => {
  it("tells every fork by its real name and links every test once", () => {
    roomy = wide;
    const html = draw("win");
    expect(html).toContain(`data-lines="${layout}"`);
    const { events, comparison } = samples.win;
    for (const e of events.filter((x) => x.type === "sprite.forked" && x.candidate_id !== "control"))
      expect(html).toContain(e.data?.sandbox_name);
    for (const c of comparison.cases)
      expect(html.match(new RegExp(`href="/evidence\\?case=${c.case_id}"`, "g"))).toHaveLength(1);
    expect(html).toContain("Test 8, Crash during payment, 2 items each: no fix fails, fix A fails, fix B passes");
  });

  it("draws no fork before one is recorded", () => {
    roomy = wide;
    const html = draw("approval");
    expect(html).not.toContain("data-lines");
    expect(text(html)).toContain("Nothing has been saved or forked yet");
  });

  it("has a glyph for each way to stop", () => {
    roomy = wide;
    const page = text(draw("mixed"));
    expect(page).toContain("Refused");
    expect(page).toContain("Stopped by an error");
    expect(page).toContain("Recommended");
  });

  it("lays the marks in the legend the way they lie on the line", () => {
    roomy = wide;
    const key = /<svg[^>]*>((?:(?!<\/svg>).)*)<\/svg>Not run/.exec(draw("win"))?.[1];
    expect(key).toBeDefined();
    expect(key?.includes("matrix(0 1 1 0 0 0)")).toBe(!wide);
  });

  it("does not call the control failed or rejected", () => {
    roomy = wide;
    expect(text(draw("win"))).toContain("Fails 10 of 13 The bug, before any fix");
    expect(text(draw("win"))).not.toMatch(/reject/i);
  });
});

it("says how agents wrote the fixes, and says nothing of it in a rehearsal", () => {
  const written = (name: SampleName) => {
    const { view, comparison, events } = samples[name];
    const real = {
      ...view,
      spec: { ...view.spec, planner_model: "a-model" },
      patches: view.patches?.map((p) => ({ ...p, origin: "coding_agent" as const })),
      agent_runs: view.agent_runs?.map((r) => ({ ...r, adapter: "claude-code" as const })),
    };
    return text(renderToStaticMarkup(<Multiverse view={real} comparison={comparison} events={events} href={() => ""} />));
  };
  expect(written("win")).toContain("written side by side, up to 2 at once");
  expect(written("mixed")).toContain("side by side");
  // One fix has nothing to be beside.
  expect(written("single")).not.toContain("fixes were written");
  expect(text(draw("win"))).not.toContain("fixes were written");
});

describe("a live event", () => {
  const { view, events } = samples.running;
  const base = events[0];
  if (!base) throw new Error("no sample event");

  it("moves the experiment and the timeline it names", () => {
    const next = applyEvent(view, { ...base, type: "experiment.state", data: { state: "deciding" } });
    expect(next.state).toBe("deciding");
    const moved = applyEvent(view, {
      ...base,
      type: "timeline.state",
      timeline_id: "tl_sample_process-lock",
      data: { state: "patch_ready" },
    });
    expect(moved.timelines?.find((t) => t.timeline_id === "tl_sample_process-lock")?.state).toBe("patch_ready");
    expect(moved.timelines?.find((t) => t.timeline_id === "tl_sample_control")?.state).toBe("verifying");
  });

  it("ignores a state it does not know", () => {
    for (const data of [{ state: "won" }, { state: 3 }, {}])
      expect(applyEvent(view, { ...base, type: "experiment.state", data })).toBe(view);
  });
});
