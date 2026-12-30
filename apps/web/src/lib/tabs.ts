import type { ExperimentState } from "@/api/types";

export const tabs = {
  replay: "Tests",
  multiverse: "Multiverse",
  comparison: "Comparison",
  plan: "Plan",
  log: "Log",
} as const;

export type Tab = keyof typeof tabs;

export const isTab = (value: string | null): value is Tab => value !== null && Object.hasOwn(tabs, value);

export function defaultTab(state: ExperimentState): Tab {
  if (state === "draft" || state === "approval_required" || state === "approved") return "plan";
  return state === "completed" || state === "inconclusive" ? "replay" : "multiverse";
}

export function recordHref(
  base: string,
  params: { id?: string | null; tab?: Tab; case?: string | null; fix?: string | null },
): string {
  const query = new URLSearchParams();
  if (params.id) query.set("id", params.id);
  if (params.tab) query.set("tab", params.tab);
  if (params.case) query.set("case", params.case);
  if (params.fix) query.set("fix", params.fix);
  const text = query.toString();
  return text ? `${base}?${text}` : base;
}

export const patchHref = (base: string, fix: string, id: string | null = null): string =>
  `${recordHref(base, { id, tab: "comparison", fix })}#patches`;
