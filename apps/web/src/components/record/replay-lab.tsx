"use client";

import { useState } from "react";
import type { CaseResult, ComparisonView, ExperimentView, InvariantId } from "@/api/types";
import { formatNumber, formatSeconds, joinWords, plural, sentence, shortHash, tidy } from "@/lib/format";
import { type Lane, lanesOf } from "@/lib/lanes";
import { groupByCase, headlineCase } from "@/lib/outcomes";
import { caseName, describeScenario, invariantWords, originWords, scenarioFacts, verdictWords } from "@/lib/words";
import { LaneTag, VerdictGlyph } from "../glyphs";
import { Code, Command, Heading, Nothing } from "../states";
import { CaseMatrix } from "./case-matrix";
import { LaneResult } from "./lane-result";

type Picked = { lane: Lane; result: CaseResult | null }[];

function SameWorkload({ picked }: { picked: Picked }) {
  const results = picked.flatMap((p) => p.result ?? []);
  if (results.length < 2) return null;
  const same = (key: "workload_digest" | "fixture_digest" | "seed") =>
    new Set(results.map((r) => r[key])).size === 1;
  const first = results[0];
  if (!first) return null;
  const equal = same("workload_digest") && same("fixture_digest") && same("seed");
  return (
    <p className="flex items-start gap-2 text-note">
      <span className="mt-1">
        <VerdictGlyph verdict={equal ? "pass" : "fail"} />
      </span>
      {equal ? (
        <span>
          Every timeline got the same requests and the same starting data. Workload{" "}
          <Code>{shortHash(first.workload_digest)}</Code>, data{" "}
          <Code>{shortHash(first.fixture_digest)}</Code>, seed <Code>{first.seed}</Code>.
        </span>
      ) : (
        <span>
          The timelines did not all get the same workload or data, so these results should not be
          compared.
        </span>
      )}
    </p>
  );
}

function Checks({ picked, wanted }: { picked: Picked; wanted: InvariantId[] }) {
  const find = (result: CaseResult | null, id: InvariantId) =>
    result?.invariants.find((i) => i.invariant === id) ?? null;
  const expected = (id: InvariantId) => {
    const found = picked.flatMap((p) => find(p.result, id) ?? [])[0]?.expected;
    return found ? sentence(found) : "";
  };
  return (
    <section aria-labelledby="checks">
      <Heading id="checks" note="The evaluator reads the database and the payment ledger itself.">
        Checks
      </Heading>
      <table className="hidden w-full table-fixed border-collapse md:table">
        <thead>
          <tr className="text-left align-bottom">
            <th scope="col" className="w-60 pb-2 font-normal text-dim">
              What must hold
            </th>
            {picked.map(({ lane }) => (
              <th key={lane.id} scope="col" className="px-3 pb-2">
                <span className="flex items-start gap-2 leading-6">
                  <LaneTag tag={lane.tag} tone={lane.tone} size="sm" />
                  {lane.title}
                </span>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {wanted.map((id) => (
            <tr key={id} className="border-t border-rule align-top">
              <th scope="row" className="py-2 pr-6 text-left font-normal">
                <span className="block font-bold">{invariantWords[id]}</span>
                <span className="block text-note text-dim">{expected(id)}</span>
              </th>
              {picked.map(({ lane, result }) => {
                const check = find(result, id);
                return (
                  <td key={lane.id} className={`px-3 py-2 ${check?.verdict === "fail" ? "bg-fail-deep" : ""}`}>
                    {check ? (
                      <span className="flex items-start gap-2">
                        <span className="mt-1">
                          <VerdictGlyph verdict={check.verdict} />
                        </span>
                        <span className={`min-w-0 ${check.verdict === "pass" ? "text-dim" : ""}`}>
                          <span className="sr-only">{verdictWords[check.verdict]}. </span>
                          {sentence(tidy(check.observed))}
                        </span>
                      </span>
                    ) : (
                      <span className="pl-6 text-dim">Not measured</span>
                    )}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
      <div className="md:hidden">
        {picked.map(({ lane, result }) => (
          <details key={lane.id} className="border-t border-rule">
            <summary className="flex min-h-12 items-center gap-3 py-2">
              <LaneTag tag={lane.tag} tone={lane.tone} size="sm" />
              <span className="font-bold">{lane.title}</span>
              <span className="ml-auto text-note whitespace-nowrap text-dim">
                {result
                  ? `${result.invariants.filter((i) => i.verdict === "pass").length} of ${wanted.length} hold`
                  : "Not run"}
              </span>
            </summary>
            <ul className="pb-3 text-note">
              {wanted.map((id) => {
                const check = find(result, id);
                return (
                  <li key={id} className="flex items-start gap-2 py-2">
                    <span className="mt-0.5">
                      <VerdictGlyph verdict={check?.verdict ?? "unknown"} />
                    </span>
                    <span className="min-w-0">
                      <span className="block font-bold">{invariantWords[id]}</span>
                      {check ? (
                        <>
                          <span className="block">{sentence(tidy(check.observed))}</span>
                          <span className="block text-dim">Expected: {check.expected}</span>
                        </>
                      ) : (
                        <span className="block text-dim">Not measured</span>
                      )}
                    </span>
                  </li>
                );
              })}
            </ul>
          </details>
        ))}
      </div>
    </section>
  );
}

/** The evaluator's own command. It measures whole patches, so it cannot be narrowed to one test. */
function RunAgain({ view, lanes }: { view: ExperimentView; lanes: Lane[] }) {
  const files = lanes.flatMap((l) => (l.patch?.validation?.accepted ? [`${l.id}.patch`] : []));
  const command = `uv run python -m lastfix.evaluation --trials ${view.spec.trials ?? 3}`;
  return (
    <div className="text-note">
      <p className="font-bold">Run the tests again</p>
      <Command>{files.length ? `${command} --patch ${files.join(" ")}` : command}</Command>
      <p className="mt-1 text-dim">
        In a checkout of commit <Code>{shortHash(view.spec.base_commit)}</Code>, with the patches from the Comparison
        page. It runs every planned and held-out test on that machine. The searched ones can differ.
      </p>
    </div>
  );
}

export function ReplayLab({
  view,
  comparison,
  caseId,
  onCase,
  patchOf,
}: {
  view: ExperimentView;
  comparison: ComparisonView | null;
  caseId: string | null;
  onCase: (caseId: string) => void;
  patchOf: (fix: string) => string;
}) {
  const [trialWanted, setTrial] = useState<number | null>(null);
  const [plays, setPlays] = useState(0);
  const cases = comparison?.cases ?? [];
  const results = comparison?.results ?? [];
  const start = headlineCase(cases, results);
  const rows = groupByCase(cases, results);
  const row = rows.find((r) => r.workload.case_id === caseId) ??
    rows.find((r) => r.workload.case_id === start?.caseId) ??
    rows[0];

  if (!comparison || results.length === 0 || !row)
    return (
      <Nothing title="Nothing has been tested yet">
        <p>
          Results show up here as each test finishes. Until then there is nothing to replay.
        </p>
      </Nothing>
    );

  const { workload } = row;
  const described = new Set(cases.map((c) => c.case_id));
  const undescribed = results.filter((r) => !described.has(r.case_id));
  const lanes = lanesOf(view);
  const trials = [...new Set([...row.byCandidate.values()].flat().map((r) => r.trial))].sort(
    (a, b) => a - b,
  );
  const trial =
    trialWanted !== null && trials.includes(trialWanted)
      ? trialWanted
      : row.workload.case_id === start?.caseId && trials.includes(start.trial)
        ? start.trial
        : (trials[0] ?? 1);
  const picked: Picked = lanes.map((lane) => ({
    lane,
    result: row.byCandidate.get(lane.id)?.find((r) => r.trial === trial) ?? null,
  }));
  const counterexamples = new Set(view.decision?.counterexample_case_ids ?? []);
  const origin = originWords[workload.origin];
  const broken = lanes
    .filter(
      (l) => l.id !== "control" && row.byCandidate.get(l.id)?.some((r) => r.verdict === "fail"),
    )
    .map((l) => l.tag);
  const evidence = picked.filter((p) => p.result);
  const running = !view.decision && !["cancelled", "failed", "inconclusive"].includes(view.state);

  return (
    <div className="grid grid-cols-1 gap-x-8 gap-y-8 xl:grid-cols-[19rem_minmax(0,1fr)]">
      <div className="hidden xl:block">
        <CaseMatrix
          rows={rows}
          lanes={lanes}
          selected={workload.case_id}
          onSelect={onCase}
          counterexamples={counterexamples}
          compact
        />
      </div>
      <label className="block xl:hidden">
        <span className="mb-1 block text-note text-dim">Test</span>
        <select
          className="field"
          value={workload.case_id}
          onChange={(e) => onCase(e.target.value)}
        >
          {rows.map((r) => (
            <option key={r.workload.case_id} value={r.workload.case_id}>
              {caseName(r.workload)}
            </option>
          ))}
        </select>
      </label>

      <div className="min-w-0 space-y-10">
        <section aria-labelledby="case-title">
          <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
            <div className="max-w-[62ch] min-w-0">
              <h2 id="case-title" className="figure text-head-m">
                {caseName(workload)}
              </h2>
              <p className="mt-2">{describeScenario(workload.params)}</p>
              <p className="mt-1 text-note text-dim">{scenarioFacts(workload.params)}</p>
              <p className="mt-3 text-note text-dim">
                <strong className="text-paper">{origin.name}.</strong> {origin.detail}{" "}
                {workload.rationale}
                {caseName(workload) !== workload.title && ` Full name: ${workload.title.toLowerCase()}.`}
                {workload.source_failure_id && (
                  <>
                    {" "}
                    From failure <Code>{workload.source_failure_id}</Code>.
                  </>
                )}
              </p>
              {counterexamples.has(workload.case_id) && (
                <p className="mt-3 inline-flex items-center gap-2 border border-fail px-3 py-1 font-bold">
                  <VerdictGlyph verdict="fail" size={12} />
                  {broken.length ? `Counterexample: this test was not in the plan, and it broke fix ${joinWords(broken)}`
                    : "Counterexample: this test was not in the plan, and it broke a fix"}
                </p>
              )}
            </div>
            <div className="flex flex-wrap items-end gap-3">
              {trials.length > 1 && (
                <fieldset>
                  <legend className="text-note text-dim">Trial</legend>
                  <div className="flex">
                    {trials.map((n) => (
                      <label
                        key={n}
                        className="flex size-11 cursor-pointer items-center justify-center border border-edge bg-white first:rounded-l-[0.7rem] last:rounded-r-[0.7rem] not-first:border-l-0 has-checked:bg-paper has-checked:font-bold has-checked:text-ink has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-paper"
                      >
                        <input
                          type="radio"
                          name="trial"
                          className="sr-only"
                          checked={n === trial}
                          onChange={() => setTrial(n)}
                        />
                        {n}
                      </label>
                    ))}
                  </div>
                </fieldset>
              )}
              <button type="button" className="button" onClick={() => setPlays((n) => n + 1)}>
                Play it again
              </button>
            </div>
          </div>

          <div
            key={`${workload.case_id}-${trial}-${plays}`}
            className="@container mt-6 border-b border-rule"
          >
            {picked.map(({ lane, result }, i) => (
              <LaneResult
                key={lane.id}
                lane={lane}
                result={result}
                workload={workload}
                headings={i === 0}
                patch={patchOf(lane.id)}
                waiting={running ? "Waiting for this test to run here." : undefined}
              />
            ))}
          </div>
          <div className="mt-4 space-y-2">
            <SameWorkload picked={picked} />
            <p className="text-note text-dim">
              This plays back recorded totals. Marks are grouped by answer, because the order in
              which requests finished was not recorded.
            </p>
            {undescribed.length > 0 && (
              <p className="flex items-start gap-2 text-note">
                <span className="mt-1">
                  <VerdictGlyph verdict="unknown" />
                </span>
                {plural(undescribed.length, "more result")} cannot be replayed, because this record
                does not describe the test: {[...new Set(undescribed.map((r) => r.case_id))].join(", ")}.
              </p>
            )}
          </div>
        </section>

        <Checks picked={picked} wanted={workload.invariants} />

        {evidence.length > 0 && (
          <details className="border-y border-rule">
            <summary className="flex min-h-12 items-center">Raw evidence for this trial, and how to run it again</summary>
            <div className="space-y-5 pb-5">
              <RunAgain view={view} lanes={lanes} />
              {evidence.map(({ lane, result }) =>
                result ? (
                  <div key={lane.id} className="text-note">
                    <p className="flex items-center gap-2 font-bold">
                      <LaneTag tag={lane.tag} tone={lane.tone} size="sm" /> {lane.title}
                    </p>
                    <p className="mt-1 text-dim">
                      Took {formatSeconds(result.duration_ms / 1000)}. Source tree{" "}
                      <Code>{result.source_tree_sha256}</Code>. Evaluator{" "}
                      <Code>{result.evaluator_version}</Code>. Result <Code>{result.result_id}</Code>.
                    </p>
                    {result.latency && (
                      <p className="mt-1">
                        {plural(result.latency.samples, "request")} timed: median{" "}
                        {formatNumber(result.latency.p50_ms, "ms")}, p95 {formatNumber(result.latency.p95_ms, "ms")},
                        slowest {formatNumber(result.latency.max_ms, "ms")}.
                      </p>
                    )}
                    {(result.evidence ?? []).length > 0 && (
                      <ul className="mt-1">
                        {(result.evidence ?? []).map((line, i) => (
                          <li key={i}>
                            <Code>{line}</Code>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                ) : null,
              )}
            </div>
          </details>
        )}
      </div>
    </div>
  );
}
