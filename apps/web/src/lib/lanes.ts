import type { ExperimentView, Hypothesis, PatchArtifact, Timeline } from "@/api/types";

export type LaneTone = "base" | "blue" | "violet" | "rose";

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

function authorOf(id: string, patch: PatchArtifact | null): string {
  if (id === "control") return "The shop as it was";
  if (!patch) return "No patch collected";
  return patch.origin === "coding_agent" ? "Written by a coding agent" : "Test patch, no agent wrote it";
}

export function lanesOf(view: ExperimentView): Lane[] {
  const timelines = view.timelines ?? [];
  const build = (id: string, tag: string, tone: LaneTone, hypothesis: Hypothesis | null): Lane => {
    const patch = (view.patches ?? []).findLast((p) => p.candidate_id === id) ?? null;
    return {
    id,
    tag,
    tone,
    title: hypothesis?.title ?? "No fix",
    author: authorOf(id, patch),
    hypothesis,
    patch,
    worker: timelines.find((t) => t.candidate_id === id && t.role !== "evaluation") ?? null,
    evaluations: timelines.filter((t) => t.candidate_id === id && t.role === "evaluation"),
    };
  };
  return [
    build("control", "0", "base", null),
    ...view.spec.hypotheses.map((h, i) =>
      build(h.candidate_id, String.fromCharCode(65 + i), tones[i % tones.length] ?? "blue", h),
    ),
  ];
}
