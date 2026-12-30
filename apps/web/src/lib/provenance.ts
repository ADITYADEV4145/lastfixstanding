import type { ExperimentView } from "@/api/types";

/** True when any patch, or the agent that should have written it, was a stand-in. */
export const isRehearsal = (view: ExperimentView): boolean =>
  (view.patches ?? []).some((p) => p.origin === "test_only") ||
  (view.agent_runs ?? []).some((r) => r.adapter === "fake");

export const REHEARSAL =
  "Rehearsal: these patches were written by hand, not by a coding agent.";

const agentNames: Record<string, string> = {
  "claude-code": "Claude Code",
  codex: "Codex",
  "gemini-cli": "Gemini CLI",
};

/** Which program wrote a patch, as the run recorded it. */
export function writerOf(view: ExperimentView, candidateId: string): string | null {
  const patch = (view.patches ?? []).findLast((p) => p.candidate_id === candidateId);
  if (!patch) return null;
  if (patch.origin === "test_only") return "Written by hand";
  const run = (view.agent_runs ?? []).findLast((r) => r.candidate_id === candidateId);
  if (!run || run.adapter === "fake") return "Written by a coding agent";
  return `Written by ${agentNames[run.adapter] ?? run.adapter}`;
}
