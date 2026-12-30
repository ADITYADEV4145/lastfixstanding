"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, type ApiError, artifactPath, toApiError } from "@/api/client";
import type {
  CandidateSummary,
  ComparisonView,
  ConnectorEvidence,
  Decision,
  ExperimentView,
  MetricId,
  PatchText,
} from "@/api/types";
import {
  describeObjective,
  headlineOf,
  metricOf,
  metricsInOrder,
  summariesOf,
} from "@/lib/decision";
import { formatBytes, formatNumber, plural, sentence } from "@/lib/format";
import { type Lane, lanesOf } from "@/lib/lanes";
import { failuresOf, withNames } from "@/lib/names";
import { groupByCase } from "@/lib/outcomes";
import { speedOf } from "@/lib/speed";
import { isTerminal, metricWords } from "@/lib/words";
import { LaneTag, VerdictGlyph, VerdictLabel } from "../glyphs";
import { Code, Heading, Nothing, Problem } from "../states";
import { CaseMatrix } from "./case-matrix";
import { GapChart } from "./gap-chart";
import { PatchViewer } from "./patch-viewer";
import { SpeedChart } from "./speed-chart";

const signs = { pass: "pass", hold: "unknown", fail: "fail", none: null } as const;

export function DecisionBlock({
  view,
  comparison = null,
}: {
  view: ExperimentView;
  comparison?: ComparisonView | null;
}) {
  const headline = headlineOf(view, comparison);
  if (!headline) return null;
  const { decision } = view;
  const sign = signs[headline.tone];
  return (
    <section aria-label="Result">
      <h2 className="figure grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 text-head-l">
        {sign && (
          <span className="mt-2">
            <VerdictGlyph verdict={sign} size={28} />
          </span>
        )}
        <span className="col-start-2">{headline.title}</span>
      </h2>
      <p className="mt-3 max-w-[68ch] whitespace-pre-wrap">{headline.detail}</p>
      {decision && (
        <>
          <p className="mt-2 max-w-[68ch] text-dim">
            {decision.counterexample_found
              ? `The search found ${plural((decision.counterexample_case_ids ?? []).length, "test")} that broke a fix after it had passed everything planned.`
              : "The search for a break found none."}{" "}
            {decision.heldout_confirmed
              ? "The held-out tests confirmed the result."
              : "No fix has passed the held-out tests."}
          </p>
          <details className="mt-1 text-note">
            <summary className="flex min-h-11 items-center text-dim">
              In the evaluator&rsquo;s own words
            </summary>
            <p className="mt-1 max-w-[72ch] [overflow-wrap:anywhere]">{decision.explanation}</p>
          </details>
        </>
      )}
    </section>
  );
}

function Role({ summary, decision }: { summary: CandidateSummary; decision: Decision }) {
  if (summary.candidate_id === "control") return <span>Baseline, for comparison</span>;
  if (decision.recommended_candidate === summary.candidate_id)
    return (
      <span className="inline-flex items-center gap-2 font-bold">
        <VerdictGlyph verdict="pass" /> Recommended
      </span>
    );
  if ((decision.tied_candidates ?? []).includes(summary.candidate_id))
    return <span className="font-bold">Tied</span>;
  return <span>{summary.qualified ? "Qualified" : "Out"}</span>;
}

function MetricCell({
  summary,
  metric,
  trials,
  href,
}: {
  summary: CandidateSummary;
  metric: MetricId;
  trials: number;
  href?: string;
}) {
  const found = metricOf(summary, metric);
  if (metric === "patch_lines" && summary.candidate_id === "control")
    return <span className="text-dim">No change to count</span>;
  if (!found || found.value === null) return <span className="text-dim">Not measured</span>;
  return (
    <>
      {href ? (
        <Link href={href} className="figure block w-fit text-head-s hover:underline hover:decoration-2 hover:underline-offset-4">
          {formatNumber(found.value, found.unit)}
        </Link>
      ) : (
        <span className="figure block text-head-s">{formatNumber(found.value, found.unit)}</span>
      )}
      {metric !== "patch_lines" && (
        <span className="block text-note text-dim">
          {trials > 1 ? `all ${trials} trials together` : "one trial"}, {plural(found.samples, "request")}
          {found.low_confidence && (
            <span className="flex items-center gap-1.5 text-paper">
              <VerdictGlyph verdict="unknown" size={12} /> Too few to be sure
            </span>
          )}
        </span>
      )}
    </>
  );
}

function Tally({ summary }: { summary: CandidateSummary }) {
  const { cases_passed: passed, cases_failed: failed, cases_other: other } = summary;
  const rows: ["pass" | "fail" | "unknown", string][] = [];
  if (passed) rows.push(["pass", failed || other ? `${passed} passed` : `All ${passed} passed`]);
  if (failed) rows.push(["fail", `${failed} failed`]);
  if (other) rows.push(["unknown", `${other} not run`]);
  return (
    <ul>
      {rows.map(([verdict, words]) => (
        <li key={verdict} className="flex items-center gap-2">
          <VerdictGlyph verdict={verdict} size={12} />{" "}
          <a href="#every-case" className="link">
            {words}
          </a>
        </li>
      ))}
      {rows.length === 0 && <li className="text-dim">None ran</li>}
    </ul>
  );
}

function Reasons({
  summary,
  view,
  comparison,
  testHref,
}: {
  summary: CandidateSummary;
  view: ExperimentView;
  comparison: ComparisonView;
  testHref: (caseId: string) => string;
}) {
  const failures = failuresOf(summary.candidate_id, comparison);
  const known = new Set(comparison.cases.map((c) => c.case_id));
  const other = (summary.rejection_reasons ?? []).filter((r) => !known.has(r.split(":")[0] ?? ""));
  if (failures.length + other.length === 0) return <span className="text-dim">Nothing</span>;
  const row = (f: (typeof failures)[number]) => (
    <li key={f.caseId}>
      <Link href={testHref(f.caseId)} className="font-bold hover:underline">
        {f.name}
      </Link>
      . {sentence(f.what)}
      {f.failed < f.ran && `, in ${f.failed} of ${f.ran} trials`}.
    </li>
  );
  return (
    <>
      <ul className="space-y-1.5">
        {failures.slice(0, 3).map(row)}
        {failures.length === 0 && other.map((r) => <li key={r}>{withNames(r, view, comparison)}</li>)}
      </ul>
      {failures.length > 3 && (
        <details className="mt-1.5">
          <summary className="flex min-h-11 items-center">{failures.length - 3} more</summary>
          <ul className="mt-1.5 space-y-1.5">{failures.slice(3).map(row)}</ul>
        </details>
      )}
    </>
  );
}

function SideBySide({
  view,
  decision,
  comparison,
  lanes,
  testHref,
  patchOf,
}: {
  view: ExperimentView;
  decision: Decision;
  comparison: ComparisonView;
  lanes: Lane[];
  testHref: (caseId: string) => string;
  patchOf: (fix: string) => string;
}) {
  const timed = comparison.cases.find((c) => c.latency_eligible);
  const behind = (metric: MetricId, fix: string) =>
    metric === "patch_lines" ? patchOf(fix) : timed && testHref(timed.case_id);
  const summaries = summariesOf(decision);
  const lane = (s: CandidateSummary) => lanes.find((l) => l.id === s.candidate_id);
  const rows: { name: string; cell: (s: CandidateSummary) => React.ReactNode }[] = [
    { name: "Outcome", cell: (s) => <Role summary={s} decision={decision} /> },
    { name: "All checks", cell: (s) =>
        s.candidate_id === "control" && s.gate_verdict === "fail" ? (
          <span>Shows the bug</span>
        ) : (
          <VerdictLabel verdict={s.gate_verdict} />
        ), },
    { name: "Tests", cell: (s) => <Tally summary={s} /> },
    ...metricsInOrder(comparison.objective, summaries).map((metric) => ({
      name: metricWords[metric],
      cell: (s: CandidateSummary) => (
        <MetricCell summary={s} metric={metric} trials={view.spec.trials ?? 3} href={behind(metric, s.candidate_id)} />
      ),
    })),
    { name: "What went wrong", cell: (s) => <Reasons summary={s} view={view} comparison={comparison} testHref={testHref} /> },
  ];
  const name = (s: CandidateSummary) => {
    const l = lane(s);
    return (
      <span className="flex items-start gap-2 leading-snug">
        {l && <LaneTag tag={l.tag} tone={l.tone} size="sm" />}
        {l?.title ?? s.candidate_id}
      </span>
    );
  };
  return (
    <>
      <table className="hidden w-full table-fixed border-collapse md:table">
        <thead>
          <tr className="align-bottom">
            <td className="w-[18%]" />
            {summaries.map((s) => (
              <th key={s.candidate_id} scope="col" className="pr-5 pb-3 text-left text-paper">
                {name(s)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.name} className="border-t border-rule align-top">
              <th scope="row" className="py-3 pr-4 text-left font-normal text-dim">
                {row.name}
              </th>
              {summaries.map((s) => (
                <td key={s.candidate_id} className="py-3 pr-5">
                  {row.cell(s)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      <div className="space-y-8 md:hidden">
        {summaries.map((s) => (
          <section key={s.candidate_id} className="border-t border-edge pt-3">
            <h3 className="font-bold">{name(s)}</h3>
            <dl className="mt-2">
              {rows.map((row) => (
                <div
                  key={row.name}
                  className="grid grid-cols-[7.5rem_minmax(0,1fr)] gap-3 border-t border-rule py-2"
                >
                  <dt className="text-dim">{row.name}</dt>
                  <dd className="min-w-0">{row.cell(s)}</dd>
                </div>
              ))}
            </dl>
          </section>
        ))}
      </div>
    </>
  );
}

const Points = ({ title, items }: { title: string; items: string[] }) =>
  items.length === 0 ? null : (
    <div>
      <h3 className="font-bold">{title}</h3>
      <ul className="mt-1 max-w-[62ch] list-disc space-y-1 pl-5 text-dim">
        {items.map((item) => (
          <li key={item}>{item}</li>
        ))}
      </ul>
    </div>
  );

const artifactWords = {
  patch: "Patch",
  results: "Every result",
  log: "Log",
  manifest: "Workload manifest",
  decision: "Decision",
  capsule: "Everything in one file",
};

function Files({
  view,
  owner,
  canExport,
}: {
  view: ExperimentView;
  owner: boolean;
  canExport: boolean;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [receipts, setReceipts] = useState<ConnectorEvidence[] | null>(null);
  const id = view.spec.experiment_id ?? "";
  const artifacts = view.artifacts ?? [];
  if (artifacts.length === 0)
    return <Nothing title="No files were saved for this experiment" />;
  return (
    <div>
      <ul className="border-t border-rule">
        {artifacts.map((a) => (
          <li
            key={a.artifact_id}
            className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2 border-b border-rule py-3"
          >
            <div className="min-w-0">
              <p>
                <span className="font-bold">{artifactWords[a.kind]}</span> <Code>{a.filename}</Code>
              </p>
              <p className="text-note text-dim">
                {formatBytes(a.size_bytes)}, SHA-256 <Code>{a.sha256}</Code>
              </p>
            </div>
            {owner && (
              <a className="button" href={artifactPath(id, a.artifact_id)} download={a.filename}>
                Download<span className="sr-only"> {a.filename}</span>
              </a>
            )}
          </li>
        ))}
      </ul>
      {!owner && (
        <p className="mt-3 text-note text-dim">Only the owner can download the files themselves.</p>
      )}
      {canExport && (
        <div className="mt-5">
          <button
            type="button"
            className="button"
            disabled={busy}
            onClick={async () => {
              setBusy(true);
              setError(null);
              try {
                setReceipts(await api.export(id));
              } catch (e) {
                setError(toApiError(e));
              } finally {
                setBusy(false);
              }
            }}
          >
            {busy ? "Exporting…" : "Export to Box"}
          </button>
          {error && (
            <div className="mt-3">
              <Problem error={error} />
            </div>
          )}
          {receipts && (
            <p role="status" className="mt-3">
              {receipts.filter((r) => r.outcome === "ok").length} of{" "}
              {plural(receipts.length, "upload")} confirmed by Box.
            </p>
          )}
        </div>
      )}
    </div>
  );
}

export function Comparison({
  view,
  comparison,
  owner,
  canExport,
  onCase,
  testHref,
  patchOf,
  fix,
  patchTexts,
}: {
  view: ExperimentView;
  comparison: ComparisonView | null;
  patchTexts: PatchText[];
  owner: boolean;
  canExport: boolean;
  onCase: (caseId: string) => void;
  testHref: (caseId: string) => string;
  patchOf: (fix: string) => string;
  /** The fix whose patch the address asks for. */
  fix: string | null;
}) {
  const lanes = lanesOf(view);
  const decision = view.decision ?? null;
  useEffect(() => {
    // The page fills in after the browser has looked for the address after the #.
    if (location.hash === "#patches") document.getElementById("patches")?.scrollIntoView();
  }, []);
  const comparable = (view.spec.trials ?? 3) >= 3;
  return (
    <div className="space-y-16">
      {decision && <DecisionBlock view={view} comparison={comparison} />}
      {!decision && !isTerminal(view.state) && (
        <Nothing title="There is no decision to show">
          <p>
            A recommendation only comes from the evaluator, once every fix has been tested or ruled
            out.
          </p>
        </Nothing>
      )}
      {decision && comparison && (
        <section aria-labelledby="side">
          <Heading id="side" note={describeObjective(comparison.objective, view.spec.trials ?? 3)}>
            Side by side
          </Heading>
          <SideBySide
            view={view}
            decision={decision}
            comparison={comparison}
            lanes={lanes}
            testHref={testHref}
            patchOf={patchOf}
          />
        </section>
      )}
      {decision && comparison && (
        <div className="grid grid-cols-1 gap-x-14 gap-y-10 lg:grid-cols-2">
          <div className="space-y-10">
            <SpeedChart comparison={comparison} lanes={lanes} decision={decision} href={testHref} />
            {comparable && (!comparison.objective.metric?.includes("latency") || !speedOf(comparison, lanes)) && (
              <GapChart
                objective={comparison.objective}
                summaries={summariesOf(decision)}
                lanes={lanes}
              />
            )}
          </div>
          <div className="space-y-6">
            <Points title="Trade-offs" items={(decision.trade_offs ?? []).map((t) => withNames(t, view, comparison))} />
            <Points title="What this run does not show" items={(decision.coverage_limits ?? []).map((t) => withNames(t, view, comparison))} />
          </div>
        </div>
      )}
      {comparison && comparison.results.length > 0 && (
        <section aria-labelledby="every-case" className="[&_h2]:scroll-mt-16">
          <Heading id="every-case" note="Trials passed, out of trials that ran. Choose a test to open it.">
            Every test
          </Heading>
          <CaseMatrix
            rows={groupByCase(comparison.cases, comparison.results)}
            lanes={lanes}
            selected={null}
            onSelect={onCase}
            counterexamples={new Set(decision?.counterexample_case_ids ?? [])}
          />
        </section>
      )}
      <section aria-labelledby="patches" className="[&_h2]:scroll-mt-16">
        <Heading id="patches" note="Nothing here is merged or deployed. The patch is yours to review.">
          Patches
        </Heading>
        <PatchViewer
          key={fix}
          lanes={lanes}
          texts={patchTexts}
          artifacts={view.artifacts ?? []}
          experimentId={view.spec.experiment_id ?? ""}
          owner={owner}
          first={fix ?? decision?.recommended_candidate ?? null}
        />
      </section>
      <section aria-labelledby="files">
        <Heading id="files">Files</Heading>
        <Files view={view} owner={owner} canExport={canExport} />
      </section>
    </div>
  );
}
