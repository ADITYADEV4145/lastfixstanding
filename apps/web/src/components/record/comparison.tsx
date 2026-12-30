"use client";

import { useState } from "react";
import { api, type ApiError, artifactPath, toApiError } from "@/api/client";
import type {
  CandidateSummary,
  ComparisonView,
  ConnectorEvidence,
  Decision,
  ExperimentView,
  MetricId,
} from "@/api/types";
import {
  describeObjective,
  headlineOf,
  metricOf,
  metricsInOrder,
  summariesOf,
} from "@/lib/decision";
import { formatBytes, formatNumber, plural } from "@/lib/format";
import { type Lane, lanesOf } from "@/lib/lanes";
import { groupByCase } from "@/lib/outcomes";
import { metricWords } from "@/lib/words";
import { LaneTag, VerdictGlyph, VerdictLabel } from "../glyphs";
import { Code, Heading, Nothing, Problem } from "../states";
import { CaseMatrix } from "./case-matrix";
import { GapChart } from "./gap-chart";
import { PatchViewer } from "./patch-viewer";

const bar = { pass: "border-pass", hold: "border-hold", fail: "border-fail", none: "border-edge" };

export function DecisionBlock({ view }: { view: ExperimentView }) {
  const headline = headlineOf(view);
  if (!headline) return null;
  const { decision } = view;
  return (
    <section aria-label="Result" className={`border-l-4 pl-5 ${bar[headline.tone]}`}>
      <h2 className="figure text-[2.5rem]">{headline.title}</h2>
      <p className="mt-3 max-w-[68ch] whitespace-pre-wrap">{headline.detail}</p>
      {decision && (
        <ul className="mt-3 space-y-1 text-sm text-dim">
          <li>
            {decision.counterexample_found
              ? `The search found ${plural((decision.counterexample_case_ids ?? []).length, "counterexample")}.`
              : "The search found no counterexample."}
          </li>
          <li>
            {decision.heldout_confirmed
              ? "The held-out cases confirmed the result."
              : "The held-out cases did not confirm a result."}
          </li>
        </ul>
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
  return <span>{summary.qualified ? "Qualified" : "Not eligible"}</span>;
}

function MetricCell({ summary, metric }: { summary: CandidateSummary; metric: MetricId }) {
  const found = metricOf(summary, metric);
  if (metric === "patch_lines" && summary.candidate_id === "control")
    return <span className="text-dim">No change to count</span>;
  if (!found || found.value === null) return <span className="text-dim">Not measured</span>;
  return (
    <>
      <span className="figure block text-2xl">{formatNumber(found.value, found.unit)}</span>
      {metric !== "patch_lines" && (
        <span className="block text-sm text-dim">
          {plural(found.samples, "sample")}
          {found.low_confidence && (
            <span className="flex items-center gap-1.5 text-paper">
              <VerdictGlyph verdict="unknown" size={13} /> Too few to be sure
            </span>
          )}
        </span>
      )}
    </>
  );
}

const Trials = ({ summary }: { summary: CandidateSummary }) => (
  <ul>
    <li className="flex items-center gap-2">
      <VerdictGlyph verdict="pass" size={13} /> {summary.cases_passed} passed
    </li>
    <li className="flex items-center gap-2">
      <VerdictGlyph verdict="fail" size={13} /> {summary.cases_failed} failed
    </li>
    <li className="flex items-center gap-2">
      <VerdictGlyph verdict="unknown" size={13} /> {summary.cases_other} without an answer
    </li>
  </ul>
);

const Reasons = ({ summary }: { summary: CandidateSummary }) => {
  const reasons = summary.rejection_reasons ?? [];
  if (reasons.length === 0) return <span className="text-dim">None</span>;
  const shown = reasons.slice(0, 3);
  const rest = reasons.slice(3);
  return (
    <>
      <ul className="space-y-1.5">
        {shown.map((r) => (
          <li key={r}>{r}</li>
        ))}
      </ul>
      {rest.length > 0 && (
        <details className="mt-1.5">
          <summary className="flex min-h-8 items-center">{plural(rest.length, "more reason")}</summary>
          <ul className="mt-1.5 space-y-1.5">
            {rest.map((r) => (
              <li key={r}>{r}</li>
            ))}
          </ul>
        </details>
      )}
    </>
  );
};

function SideBySide({
  decision,
  comparison,
  lanes,
}: {
  decision: Decision;
  comparison: ComparisonView;
  lanes: Lane[];
}) {
  const summaries = summariesOf(decision);
  const lane = (s: CandidateSummary) => lanes.find((l) => l.id === s.candidate_id);
  const rows: { name: string; cell: (s: CandidateSummary) => React.ReactNode }[] = [
    { name: "Outcome", cell: (s) => <Role summary={s} decision={decision} /> },
    { name: "All checks", cell: (s) => <VerdictLabel verdict={s.gate_verdict} /> },
    { name: "Trials", cell: (s) => <Trials summary={s} /> },
    ...metricsInOrder(comparison.objective, summaries).map((metric) => ({
      name: metricWords[metric],
      cell: (s: CandidateSummary) => <MetricCell summary={s} metric={metric} />,
    })),
    { name: "What went wrong", cell: (s) => <Reasons summary={s} /> },
  ];
  const name = (s: CandidateSummary) => {
    const l = lane(s);
    return (
      <span className="flex items-start gap-2 leading-snug">
        {l && <LaneTag tag={l.tag} tone={l.tone} small />}
        {l?.title ?? s.candidate_id}
      </span>
    );
  };
  return (
    <>
      <table className="hidden w-full table-fixed border-collapse text-sm md:table">
        <thead>
          <tr className="align-bottom">
            <td className="w-[18%]" />
            {summaries.map((s) => (
              <th key={s.candidate_id} scope="col" className="pr-5 pb-3 text-left text-base">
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
            <h3 className="text-base font-bold">{name(s)}</h3>
            <dl className="mt-2 text-sm">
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
              <p className="text-sm text-dim">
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
        <p className="mt-3 text-sm text-dim">Only the owner can download the files themselves.</p>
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
}: {
  view: ExperimentView;
  comparison: ComparisonView | null;
  owner: boolean;
  canExport: boolean;
  onCase: (caseId: string) => void;
}) {
  const lanes = lanesOf(view);
  const decision = view.decision ?? null;
  return (
    <div className="space-y-14">
      <DecisionBlock view={view} />
      {!decision && (
        <Nothing title="There is no decision to show">
          <p>
            A recommendation only comes from the evaluator, once every fix has been tested or ruled
            out.
          </p>
        </Nothing>
      )}
      {decision && comparison && (
        <section aria-labelledby="side">
          <Heading id="side" note={describeObjective(comparison.objective)}>
            Side by side
          </Heading>
          <SideBySide decision={decision} comparison={comparison} lanes={lanes} />
        </section>
      )}
      {decision && comparison && (
        <div className="grid grid-cols-1 gap-12 lg:grid-cols-2">
          <GapChart
            objective={comparison.objective}
            summaries={summariesOf(decision)}
            lanes={lanes}
          />
          <div className="space-y-6">
            <Points title="Trade-offs" items={decision.trade_offs ?? []} />
            <Points title="What this run does not show" items={decision.coverage_limits ?? []} />
          </div>
        </div>
      )}
      {comparison && comparison.results.length > 0 && (
        <section aria-labelledby="every-case">
          <Heading id="every-case" note="Trials passed out of trials run. Choose a case to replay it.">
            Every case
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
      <section aria-labelledby="patches">
        <Heading id="patches" note="Nothing here is merged or deployed. The patch is yours to review.">
          Patches
        </Heading>
        <PatchViewer
          lanes={lanes}
          artifacts={view.artifacts ?? []}
          experimentId={view.spec.experiment_id ?? ""}
          owner={owner}
        />
      </section>
      <section aria-labelledby="files">
        <Heading id="files">Files</Heading>
        <Files view={view} owner={owner} canExport={canExport} />
      </section>
    </div>
  );
}
