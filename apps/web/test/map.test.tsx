import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { Multiverse } from "@/components/record/multiverse";
import { applyEvent } from "@/hooks/use-experiment";
import { samples } from "../fixtures/build";

vi.mock("@/hooks/use-media", () => ({ useMedia: () => true }));

describe("the map", () => {
  it("draws every fork with its real sandbox name", () => {
    const { view, comparison, events } = samples.win;
    const html = renderToStaticMarkup(
      <Multiverse view={view} comparison={comparison} events={events} />,
    );
    for (const timeline of view.timelines ?? []) expect(html).toContain(timeline.sandbox_name);
    expect(html.match(/class="react-flow__node[ "]/g)).toHaveLength(8);
    expect(html).toContain("Timeline A. Take the stock in one statement. sample-atomic-update. Qualified.");
  });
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
