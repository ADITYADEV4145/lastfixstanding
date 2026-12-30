import type { ExperimentView, ForkcastEvent } from "@/api/types";
import { formatSeconds } from "./format";

/** The saved computer was fingerprinted before and after. Null when that was not recorded. */
export function untouched(view: ExperimentView): boolean | null {
  const { template_tree_before: before, template_tree_after: after } = view.facts ?? {};
  return typeof before === "string" && typeof after === "string" ? before === after : null;
}

/** Whether fixes were written at the same time, as measured. Null when it was not. */
export function sideBySide(view: ExperimentView, events: ForkcastEvent[]): { peak: number; words: string } | null {
  const measured =
    view.facts?.parallelism ?? events.findLast((e) => e.data?.peak_parallel_workers)?.data;
  if (typeof measured !== "object" || !measured) return null;
  const { peak_parallel_workers: peak, overlap_seconds: seconds } = measured as Record<string, unknown>;
  if (typeof peak !== "number") return null;
  const time = typeof seconds === "number" ? `, for ${formatSeconds(seconds)}` : "";
  return { peak, words: peak > 1 ? `up to ${peak} at once${time}` : "one after the other" };
}
