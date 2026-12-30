"use client";

import Link from "next/link";
import { api } from "@/api/client";
import type { DemoReport } from "@/api/types";
import { useLoad } from "@/hooks/use-load";
import { plural } from "@/lib/format";
import { lanesOf } from "@/lib/lanes";
import { headlineCase } from "@/lib/outcomes";
import { recordHref } from "@/lib/tabs";
import { describeScenario, modeWords } from "@/lib/words";
import { ForkStem } from "./fork-stem";
import { DecisionBlock } from "./record/comparison";
import { LaneResult } from "./record/lane-result";
import { RecordedBar } from "./recorded-bar";
import { Code, Loading, Nothing, Problem } from "./states";

function Intro({ report }: { report: DemoReport | null }) {
  return (
    <div className="mx-auto max-w-[84rem] px-4 pt-10 pb-10 sm:px-8 lg:pt-14">
      <h1 className="figure text-[clamp(2.75rem,7vw,5.25rem)]">
        Don&rsquo;t predict the future. Run it.
      </h1>
      <p className="mt-5 max-w-[64ch] text-lg leading-relaxed">
        Forkcast takes one bug and one saved computer, forks that computer once for every possible
        fix, and has a coding agent write each fix in its own copy. Then it attacks them all with
        the same workload. The agents never see the evaluator, and sometimes nobody wins.
      </p>
      {report && (
        <div className="mt-7 flex flex-wrap gap-3">
          <Link href="/evidence?tab=replay" className="button button-main">
            Open the evidence
          </Link>
          <Link href="/evidence?tab=multiverse" className="button">
            See the forks
          </Link>
        </div>
      )}
    </div>
  );
}

export function Story({ report }: { report: DemoReport }) {
  const { experiment: view, comparison } = report;
  const lanes = lanesOf(view);
  const start = headlineCase(comparison.cases, comparison.results);
  const workload = comparison.cases.find((c) => c.case_id === start?.caseId);
  const results = comparison.results.filter(
    (r) => r.case_id === start?.caseId && r.trial === start.trial,
  );
  const { issue } = view.spec;
  const mode = modeWords[view.spec.mode];
  return (
    <div className="mx-auto max-w-[84rem] space-y-16 px-4 pb-20 sm:px-8">
      {workload && start ? (
        <section aria-labelledby="one-case">
          <h2 id="one-case" className="figure text-[2rem]">
            {workload.title}
          </h2>
          <p className="mt-2 max-w-[68ch] text-dim">{describeScenario(workload.params)}</p>
          <div className="mt-6 grid lg:grid-cols-[12rem_5rem_minmax(0,1fr)]">
            <div className="flex flex-col justify-center gap-5 pb-6 lg:pb-0">
              <div>
                <p className="text-sm text-dim">The bug</p>
                <p className="leading-snug font-bold">{issue?.title ?? view.spec.goal}</p>
              </div>
              <div className="border-2 border-paper px-4 py-3">
                <p className="leading-snug font-bold">One saved computer</p>
                <p className="text-sm">
                  {view.spec.checkpoint_id ? (
                    <Code>{view.spec.checkpoint_id}</Code>
                  ) : (
                    <span className="text-dim">Checkpoint not recorded</span>
                  )}
                </p>
              </div>
            </div>
            <div className="hidden lg:block">
              <ForkStem lanes={lanes} />
            </div>
            <div className="grid auto-rows-fr border-b border-rule">
              {lanes.map((lane, i) => (
                <LaneResult
                  key={lane.id}
                  lane={lane}
                  result={results.find((r) => r.candidate_id === lane.id) ?? null}
                  workload={workload}
                  headings={i === 0}
                />
              ))}
            </div>
          </div>
          <p className="mt-4 text-sm text-dim">
            This is one of {plural(comparison.cases.length, "case")}, trial {start.trial}.{" "}
            {comparison.results.length} results were recorded in this run.{" "}
            <Link
              className="link text-paper"
              href={recordHref("/evidence", { tab: "replay", case: workload.case_id })}
            >
              Replay the others
            </Link>
          </p>
        </section>
      ) : (
        <Nothing title="This run holds no test results">
          <p>The rest of its record is still open to read.</p>
        </Nothing>
      )}
      <div>
        <DecisionBlock view={view} />
        <p className="mt-6 flex flex-wrap gap-3">
          <Link href="/evidence?tab=comparison" className="button">
            Compare every fix
          </Link>
          <Link href="/evidence?tab=plan" className="button">
            Read the approved plan
          </Link>
        </p>
      </div>
      <section aria-labelledby="where">
        <h2 id="where" className="figure text-[1.75rem]">
          {mode.name}
        </h2>
        <p className="mt-2 max-w-[68ch] text-dim">
          {mode.detail} The page you are reading only plays the recording back. Starting a new
          experiment is up to the owner.
        </p>
      </section>
    </div>
  );
}

export function Home() {
  const { data, error, loading, reload } = useLoad("demo", api.demo);
  return (
    <>
      {data && <RecordedBar report={data} />}
      <Intro report={data} />
      {data && <Story report={data} />}
      {!data && (
        <div className="mx-auto max-w-[84rem] px-4 pb-20 sm:px-8">
          {loading && <Loading what="the recorded run" />}
          {error?.status === 404 && (
            <Nothing title="No run has been published yet">
              <p>
                When the owner publishes a finished experiment, it opens here with all of its
                evidence.
              </p>
            </Nothing>
          )}
          {error && error.status !== 404 && <Problem error={error} retry={reload} />}
        </div>
      )}
    </>
  );
}
