import type { ExperimentView, Hypothesis } from "@/api/types";
import { sentence } from "./format";

/** The same rule as on the server, so a run that stopped before its first patch is labelled too. */
export const isRehearsal = (view: ExperimentView): boolean =>
  (view.spec.planner_model ?? "").startsWith("rehearsal") ||
  (view.patches ?? []).some((p) => p.origin === "test_only") ||
  (view.agent_runs ?? []).some((r) => r.adapter === "fake") ||
  view.spec.hypotheses.some((h) => h.replay?.origin === "test_only");

export const REHEARSAL =
  "Rehearsal: these fixes were prepared in advance, not written during this run.";
export const REHEARSAL_SHORT = "Rehearsal: fixes prepared in advance";

const agentNames: Record<string, string> = {
  "claude-code": "Claude Code",
  codex: "Codex",
  "gemini-cli": "Gemini CLI",
  "lastfix-loop": "the built-in agent",
};

/** Which program wrote a patch, as the run recorded it. */
export function writerOf(view: ExperimentView, candidateId: string): string | null {
  const patch = (view.patches ?? []).findLast((p) => p.candidate_id === candidateId);
  if (!patch) return null;
  if (patch.origin === "test_only") return "Prepared in advance";
  if (patch.origin === "replayed") return "The champion's patch, from an earlier run";
  const run = (view.agent_runs ?? []).findLast((r) => r.candidate_id === candidateId);
  if (!run || run.adapter === "fake") return "Written by a coding agent";
  return `Written by ${agentNames[run.adapter] ?? run.adapter}`;
}

/** A rehearsal puts "Rehearsal:" before each name. The page says it once, on top, for all of them. */
export const titleOfFix = (view: ExperimentView, hypothesis: Hypothesis): string =>
  isRehearsal(view) ? sentence(hypothesis.title.replace(/^rehearsal:\s*/i, "")) : hypothesis.title;
