import type { ExperimentView, Hypothesis, PatchArtifact, Timeline } from "@/api/types";
import { titleOfFix, writerOf } from "./provenance";

export type LaneTone = "slate" | "blue" | "violet" | "rose";

export interface Lane {
  id: string;
  tag: string;
  tone: LaneTone;
  title: string;
  author: string;
  hypothesis: Hypothesis | null;
  patch: PatchArtifact | null;
  worker: Timeline | null;
  evaluations: Timeline[];
}

const tones: LaneTone[] = ["blue", "violet", "rose"];

export function lanesOf(view: ExperimentView): Lane[] {
  const timelines = view.timelines ?? [];
  const build = (id: string, tag: string, tone: LaneTone, hypothesis: Hypothesis | null): Lane => ({
    id,
    tag,
    tone,
    title: hypothesis ? titleOfFix(view, hypothesis) : "No fix",
    author:
      id === "control" ? "The shop as it was" : (writerOf(view, id) ?? "No patch collected"),
    hypothesis,
    patch: (view.patches ?? []).findLast((p) => p.candidate_id === id) ?? null,
    worker: timelines.find((t) => t.candidate_id === id && t.role !== "evaluation") ?? null,
    evaluations: timelines.filter((t) => t.candidate_id === id && t.role === "evaluation"),
  });
  return [
    build("control", "0", "slate", null),
    ...view.spec.hypotheses.map((h, i) =>
      build(h.candidate_id, String.fromCharCode(65 + i), tones[i % tones.length] ?? "blue", h),
    ),
  ];
}
