"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import type {
  ComparisonView,
  ConnectorEvidence,
  ExperimentView,
  FailureMatch,
  ForkcastEvent,
} from "@/api/types";
import { lanesOf } from "@/lib/lanes";
import { defaultTab, isTab, recordHref, type Tab, tabs } from "@/lib/tabs";
import { Comparison } from "./comparison";
import { LogView } from "./log-view";
import { Multiverse } from "./multiverse";
import { PlanView } from "./plan-view";
import { ReplayLab } from "./replay-lab";

export const titleOf = (view: ExperimentView) => {
  const text = view.spec.issue?.title ?? view.spec.goal;
  return text.length > 110 ? `${text.slice(0, 108).trimEnd()}…` : text;
};

/** The same evidence for the owner's live experiment and for the public copy. */
export function Record({
  base,
  id = null,
  view,
  comparison,
  events,
  receipts = null,
  matches = null,
  owner,
  canExport = false,
  planAction,
}: {
  base: string;
  id?: string | null;
  view: ExperimentView;
  comparison: ComparisonView | null;
  events: ForkcastEvent[];
  receipts?: ConnectorEvidence[] | null;
  matches?: FailureMatch[] | null;
  owner: boolean;
  canExport?: boolean;
  planAction?: React.ReactNode;
}) {
  const router = useRouter();
  const params = useSearchParams();
  const asked = params.get("tab");
  const tab: Tab = isTab(asked) ? asked : defaultTab(view.state);
  const caseId = params.get("case");
  const openCase = (next: string) =>
    router.replace(recordHref(base, { id, tab: "replay", case: next }), {
      scroll: tab !== "replay",
    });
  return (
    <>
      <nav aria-label="Evidence" className="mb-8 border-b border-rule">
        <ul className="-mb-px flex flex-wrap gap-x-4 text-sm sm:gap-x-8 sm:text-base">
          {(Object.keys(tabs) as Tab[]).map((name) => (
            <li key={name}>
              <Link
                href={recordHref(base, { id, tab: name, case: caseId })}
                replace
                scroll={false}
                aria-current={name === tab ? "page" : undefined}
                className="flex min-h-11 items-center border-b-2 border-transparent text-dim hover:text-paper aria-[current]:border-paper aria-[current]:text-paper"
              >
                {tabs[name]}
              </Link>
            </li>
          ))}
        </ul>
      </nav>
      {tab === "replay" && (
        <ReplayLab view={view} comparison={comparison} caseId={caseId} onCase={openCase} />
      )}
      {tab === "multiverse" && <Multiverse view={view} comparison={comparison} events={events} />}
      {tab === "comparison" && (
        <Comparison
          view={view}
          comparison={comparison}
          owner={owner}
          canExport={canExport}
          onCase={openCase}
        />
      )}
      {tab === "plan" && <PlanView view={view}>{planAction}</PlanView>}
      {tab === "log" && (
        <LogView events={events} lanes={lanesOf(view)} receipts={receipts} matches={matches} />
      )}
    </>
  );
}
