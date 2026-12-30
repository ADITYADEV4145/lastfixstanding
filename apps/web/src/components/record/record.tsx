"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import type {
  ComparisonView,
  ExperimentView,
  LastFixEvent,
  PatchText,
} from "@/api/types";
import { headlineOf } from "@/lib/decision";
import { sentence } from "@/lib/format";
import { lanesOf } from "@/lib/lanes";
import { experimentStateWords } from "@/lib/words";
import { defaultTab, isTab, patchHref, recordHref, type Tab, tabs } from "@/lib/tabs";
import { VerdictGlyph } from "../glyphs";
import { Comparison } from "./comparison";
import { LogView } from "./log-view";
import { Multiverse } from "./multiverse";
import { PlanView } from "./plan-view";
import { ReplayLab } from "./replay-lab";

export const titleOf = (view: ExperimentView) => {
  const text = view.spec.issue?.title ?? view.spec.goal;
  return text.length > 110 ? `${text.slice(0, 108).trimEnd()}…` : text;
};

/** What the bug is called, and what became of the experiment. */
export const RecordTitle = ({ view, state = true }: { view: ExperimentView; state?: boolean }) => (
  <div className="mb-3 flex flex-wrap items-baseline justify-between gap-x-8 gap-y-1">
    <h1 className="figure text-head-m">{titleOf(view)}</h1>
    {state && <p className="text-note text-dim">{experimentStateWords[view.state]}</p>}
  </div>
);

/** One block for a run that ended without a decision: what happened, what is kept, what to do next. */
function Ended({ view, owner }: { view: ExperimentView; owner: boolean }) {
  if (view.decision) return null;
  const headline = headlineOf(view);
  if (!headline)
    return view.error ? (
      <p role="alert" className="mb-6 flex max-w-[80ch] items-start gap-2">
        <span className="mt-1">
          <VerdictGlyph verdict="fail" />
        </span>
        {view.error}
      </p>
    ) : null;
  const glyph = { fail: "fail", hold: "infra_error", pass: "pass", none: null } as const;
  const kept = view.state !== "cancelled" && (view.timelines ?? []).length > 0;
  return (
    <section aria-label="Result" className="mt-5 mb-8">
      <h2 className="figure flex items-center gap-3 text-head-l">
        {glyph[headline.tone] && <VerdictGlyph verdict={glyph[headline.tone] ?? "unknown"} size={28} />}
        {headline.title}
      </h2>
      <p className="mt-2 max-w-[72ch] [overflow-wrap:anywhere]">{sentence(headline.detail)}</p>
      {kept && <p className="mt-1 text-dim">Everything recorded until then is kept below. There is no decision.</p>}
      {owner && (
        <Link href="/workspace#new" className="button mt-4">
          Write a new plan
        </Link>
      )}
    </section>
  );
}

/** The same evidence for the owner's live experiment and for the public copy. */
export function Record({
  base,
  id = null,
  view,
  comparison,
  events,
  patchTexts = [],
  owner,
  canExport = false,
  planAction,
}: {
  base: string;
  id?: string | null;
  view: ExperimentView;
  comparison: ComparisonView | null;
  events: LastFixEvent[];
  patchTexts?: PatchText[];
  owner: boolean;
  canExport?: boolean;
  planAction?: React.ReactNode;
}) {
  const router = useRouter();
  const params = useSearchParams();
  const asked = params.get("tab");
  const tab: Tab = isTab(asked) ? asked : defaultTab(view.state);
  const caseId = params.get("case");
  const testHref = (next: string) => recordHref(base, { id, tab: "replay", case: next });
  const patchOf = (fix: string) => patchHref(base, fix, id);
  const openCase = (next: string) =>
    router.replace(testHref(next), {
      scroll: tab !== "replay",
    });
  return (
    <>
      <Ended view={view} owner={owner} />
      <nav aria-label="Evidence" className="mb-8 border-b border-rule">
        <ul className="-mb-px flex flex-wrap gap-x-4 text-note sm:gap-x-8 sm:text-body">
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
        <ReplayLab view={view} comparison={comparison} caseId={caseId} onCase={openCase} patchOf={patchOf} />
      )}
      {tab === "multiverse" && (
        <Multiverse
          view={view}
          comparison={comparison}
          events={events}
          href={testHref}
        />
      )}
      {tab === "comparison" && (
        <Comparison
          view={view}
          comparison={comparison}
          owner={owner}
          canExport={canExport}
          onCase={openCase}
          testHref={testHref}
          patchOf={patchOf}
          fix={params.get("fix")}
          patchTexts={patchTexts}
        />
      )}
      {tab === "plan" && <PlanView view={view}>{planAction}</PlanView>}
      {tab === "log" && (
        <LogView view={view} comparison={comparison} events={events} lanes={lanesOf(view)} />
      )}
    </>
  );
}
