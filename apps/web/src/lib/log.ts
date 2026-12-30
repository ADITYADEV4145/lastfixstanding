import type { ComparisonView, ExperimentView, ForkcastEvent } from "@/api/types";
import { plural } from "./format";
import { lanesOf } from "./lanes";
import { withNames } from "./names";
import { experimentStateWords, timelineStateWords } from "./words";

const groups: Record<string, string> = {
  fixed: "planned tests",
  memory: "the search",
  generated: "the search",
  heldout: "held-out tests",
};

export type LogEntry =
  | { kind: "event"; event: ForkcastEvent }
  | { kind: "results"; name: string; events: ForkcastEvent[]; failed: number; unsure: number };

/** Results that arrived one after another become one entry. Everything else stays on its own. */
export function foldLog(events: ForkcastEvent[]): LogEntry[] {
  const entries: LogEntry[] = [];
  for (const event of events) {
    if (event.type !== "evaluation.case.completed") {
      entries.push({ kind: "event", event });
      continue;
    }
    const name = groups[String(event.data?.origin)] ?? "tests";
    const last = entries.at(-1);
    const verdict = event.data?.verdict;
    const entry =
      last?.kind === "results" && last.name === name
        ? last
        : ({ kind: "results", name, events: [], failed: 0, unsure: 0 } satisfies LogEntry);
    if (entry !== last) entries.push(entry);
    entry.events.push(event);
    if (verdict === "fail") entry.failed += 1;
    else if (verdict !== "pass") entry.unsure += 1;
  }
  return entries;
}

export const foldWords = (entry: Extract<LogEntry, { kind: "results" }>): string => {
  const { events, failed, unsure, name } = entry;
  const bad = [failed && `${failed} failed`, unsure && `${unsure} could not run`].filter(Boolean);
  return `${plural(events.length, "result")} from ${name}, ${bad.join(", ") || "all passed"}`;
};

/** An event in words. What the server wrote is kept beside it, unchanged. */
export function eventWords(event: ForkcastEvent, view: ExperimentView, comparison: ComparisonView | null): string {
  const state = String(event.data?.state ?? "");
  const lane = lanesOf(view).find((l) => l.id === event.candidate_id);
  const why = /\bis now [^:]+: (.+)$/s.exec(event.message)?.[1];
  const more = why ? `: ${withNames(why, view, comparison)}` : "";
  if (event.type === "experiment.state" && Object.hasOwn(experimentStateWords, state))
    return `${experimentStateWords[state as keyof typeof experimentStateWords]}${more}`;
  if (event.type === "timeline.state" && lane && Object.hasOwn(timelineStateWords, state)) {
    const word = timelineStateWords[state as keyof typeof timelineStateWords];
    return `${lane.id === "control" ? "No fix" : `Fix ${lane.tag}`}, ${word.toLowerCase()}${more}`;
  }
  if (event.type === "evaluation.case.completed") {
    const name = comparison?.cases.find((c) => c.case_id === event.data?.case_id);
    const verdict = String(event.data?.verdict ?? "").replaceAll("_", " ");
    if (name)
      return `${withNames(name.case_id, view, comparison)}, trial ${event.data?.trial}: ${verdict}`;
  }
  return withNames(event.message || event.type, view, comparison);
}
