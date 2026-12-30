"use client";

import Link from "next/link";
import { api } from "@/api/client";
import type { DemoReport, WorkloadCase } from "@/api/types";
import { useLoad } from "@/hooks/use-load";
import { formatMoment, plural, shortHash } from "@/lib/format";
import { type Lane, lanesOf } from "@/lib/lanes";
import { brokenBy, headlineCase } from "@/lib/outcomes";
import { isRehearsal, writerOf } from "@/lib/provenance";
import { recordHref } from "@/lib/tabs";
import { caseName, describeScenario, modeWords } from "@/lib/words";
import { DecisionBlock } from "./record/comparison";
import { LaneResult } from "./record/lane-result";
import { SpeedChart } from "./record/speed-chart";
import { RunBar } from "./run-bar";
import { RunStage } from "./stage/run-stage";
import { Excerpt, textFor } from "./stage/scenes";
import { Code, Loading, Nothing, Problem } from "./states";

function Lanes({
  report,
  lanes,
  workload,
  trial,
}: {
  report: DemoReport;
  lanes: Lane[];
  workload: WorkloadCase;
  trial: number;
}) {
  const results = report.comparison.results.filter(
    (r) => r.case_id === workload.case_id && r.trial === trial,
  );
  return (
    <div className="@container border-b border-rule">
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
  );
}

const replayOf = (caseId: string) => recordHref("/evidence", { tab: "replay", case: caseId });
const wide = "mx-auto max-w-[84rem] px-4 sm:px-8";

function WhoDidWhat({ report }: { report: DemoReport }) {
  const { experiment: view } = report;
  const { spec, approval } = view;
  const mode = modeWords[spec.mode];
  const forks = new Set(
    report.events
      .filter((e) => e.type === "sprite.forked")
      .map((e) => String(e.data?.sandbox_name ?? e.seq)),
  ).size;
  const writers = new Set(
    lanesOf(view).slice(1).flatMap((l) => writerOf(view, l.id)?.replace("Written by ", "") ?? []),
  );
  const rows: [string, React.ReactNode][] = [
    [
      "Reported the bug",
      spec.issue ? (
        <>
          Issue {spec.issue.number} in {spec.issue.repo_owner}/{spec.issue.repo_name},{" "}
          {spec.issue.source === "sprites_connector"
            ? "read from GitHub through the Sprites connector."
            : "read from a local file, not from GitHub."}
        </>
      ) : (
        "The owner, by hand."
      ),
    ],
    [
      "Wrote the fixes",
      isRehearsal(view) ? (
        <>By hand, for this rehearsal. No coding agent took part.</>
      ) : (
        <>
          {[...writers].join(" and ") || "Nobody yet"}, each fix in its own {mode.one}. The agents
          never had the evaluator or its tests.
        </>
      ),
    ],
    [
      "Judged them",
      <>
        The evaluator, a separate program. It puts each patch on a fresh fork, sends the requests,
        and reads the database and the payment ledger itself. Version{" "}
        <Code>{spec.evaluator_version}</Code>.
      </>,
    ],
    [
      "Approved the plan",
      approval ? (
        <>
          The owner, {formatMoment(approval.approved_at)}. The approval covers one exact plan,
          fingerprint <Code>{shortHash(approval.spec_sha256, 16)}</Code>.
        </>
      ) : (
        "No approval is recorded."
      ),
    ],
    [
      "Ran it",
      <>
        {mode.name}, {formatMoment(report.recorded_at)}. {mode.detail}{" "}
        {forks > 0 && `The log holds ${plural(forks, "fork")}, named one by one.`}
      </>,
    ],
  ];
  return (
    <section aria-labelledby="who" className={wide}>
      <h2 id="who" className="figure text-[2.5rem]">
        Who did what
      </h2>
      <dl className="mt-6 border-b border-rule">
        {rows.map(([name, value]) => (
          <div
            key={name}
            className="grid grid-cols-1 gap-x-10 gap-y-1 border-t border-rule py-4 md:grid-cols-[15rem_minmax(0,1fr)]"
          >
            <dt className="figure text-2xl">{name}</dt>
            <dd className="max-w-[72ch]">{value}</dd>
          </div>
        ))}
      </dl>
      <p className="mt-4 text-sm">
        <Link href="/evidence?tab=log" className="link">
          Read the log and the receipts
        </Link>
      </p>
    </section>
  );
}

export function Story({ report }: { report: DemoReport }) {
  const { experiment: view, comparison } = report;
  const lanes = lanesOf(view);
  const start = headlineCase(comparison.cases, comparison.results);
  const workload = comparison.cases.find((c) => c.case_id === start?.caseId);
  const broke = brokenBy(view.decision, comparison);
  const broken = lanes.find((l) => l.id === broke?.candidateId);
  const planned = view.spec.initial_cases.length;
  const winner = lanes.find((l) => l.id === view.decision?.recommended_candidate);
  const patch = textFor(report, winner?.id);
  return (
    <div className="space-y-24 pb-24">
      <RunStage report={report} />
      {workload && start ? (
        <section aria-labelledby="one-case" className={wide}>
          <h2 id="one-case" className="figure text-[2.5rem]">
            {workload.params.buyers === 1
              ? "One buyer"
              : `The same ${workload.params.buyers} buyers`}{" "}
            in {["", "one", "two", "three", "four"][lanes.length] ?? lanes.length} shops
          </h2>
          <p className="mt-2 max-w-[72ch] text-dim">{describeScenario(workload.params)}</p>
          <div className="mt-6">
            <Lanes report={report} lanes={lanes} workload={workload} trial={start.trial} />
          </div>
          <p className="mt-4 text-sm text-dim">
            One of {plural(comparison.cases.length, "test")}, trial {start.trial} of{" "}
            {view.spec.trials ?? 3}.{" "}
            <Link className="link text-paper" href={replayOf(workload.case_id)}>
              See the others
            </Link>
          </p>
        </section>
      ) : (
        <div className={wide}>
          <Nothing title="This run holds no test results">
            <p>The rest of its record is still open to read.</p>
          </Nothing>
        </div>
      )}
      {broke && broken && (
        <section aria-labelledby="broke" className={wide}>
          <h2 id="broke" className="figure text-[2.5rem]">
            {broke.workload.params.restart_during_auth
              ? `Fix ${broken.tag} passed all ${planned} planned tests. Then the shop crashed.`
              : `Fix ${broken.tag} passed all ${planned} planned tests. Then came one nobody planned.`}
          </h2>
          <p className="mt-2 max-w-[72ch] text-dim">
            The evaluator went looking for a test that breaks it.{" "}
            {describeScenario(broke.workload.params)}
          </p>
          <div className="mt-6">
            <Lanes
              report={report}
              lanes={[broken, ...lanes.filter((l) => l.id !== "control" && l.id !== broken.id)]}
              workload={broke.workload}
              trial={broke.trial}
            />
          </div>
          <p className="mt-4 text-sm">
            <Link className="link" href={replayOf(broke.workload.case_id)}>
              See every check for &ldquo;{caseName(broke.workload)}&rdquo;
            </Link>
          </p>
        </section>
      )}
      <div className={`${wide} grid grid-cols-1 items-start gap-x-14 gap-y-12 lg:grid-cols-2`}>
        <div>
          <DecisionBlock view={view} comparison={comparison} />
          <p className="mt-7 flex flex-wrap gap-3">
            <Link href="/evidence?tab=comparison" className="button">
              Compare the fixes
            </Link>
            <Link href="/evidence?tab=plan" className="button">
              Read the approved plan
            </Link>
          </p>
        </div>
        {patch && winner ? (
          <div className="min-w-0">
            <Excerpt text={patch.text} most={20} />
            <p className="mt-3 text-sm text-dim">
              {winner.author}. {winner.patch?.lines_added} lines added,{" "}
              {winner.patch?.lines_removed} removed.{" "}
              <Link href="/evidence?tab=comparison#patches" className="link text-paper">
                Read the whole patch
              </Link>
            </p>
          </div>
        ) : (
          <SpeedChart comparison={comparison} lanes={lanes} decision={view.decision ?? null} />
        )}
      </div>
      <WhoDidWhat report={report} />
    </div>
  );
}

function Welcome() {
  return (
    <div className={`${wide} pt-12 pb-10 lg:pt-16`}>
      <h1 className="figure text-[clamp(2.75rem,8vw,6rem)] leading-[0.95]">
        <span className="block lg:inline">Don&rsquo;t predict the future.</span>{" "}
        <span className="block lg:inline">Run it.</span>
      </h1>
      <p className="mt-6 max-w-[60ch] text-lg leading-relaxed">
        Forkcast takes one bug, forks one saved computer for every possible fix, and has a coding
        agent write each fix in its own fork. Then a separate evaluator runs the same tests on all
        of them.
      </p>
    </div>
  );
}

export function Home() {
  const { data, error, loading, reload } = useLoad("demo", api.demo);
  if (data)
    return (
      <>
        <RunBar view={data.experiment} recordedAt={data.recorded_at} />
        <Story report={data} />
      </>
    );
  return (
    <>
      <Welcome />
      <div className={`${wide} pb-20`}>
        {loading && <Loading what="the recorded run" />}
        {error?.status === 404 && (
          <Nothing title="No run has been published yet">
            <p>
              When the owner publishes a finished experiment, it opens here with all of its evidence.
            </p>
          </Nothing>
        )}
        {error && error.status !== 404 && <Problem error={error} retry={reload} />}
      </div>
    </>
  );
}
