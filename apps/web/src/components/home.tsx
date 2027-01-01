"use client";

import Link from "next/link";
import { api } from "@/api/client";
import type { DemoReport, WorkloadCase } from "@/api/types";
import { useLoad } from "@/hooks/use-load";
import { formatMoment, lowerFirst, plural, shortHash } from "@/lib/format";
import { type Lane, lanesOf } from "@/lib/lanes";
import { brokenBy, headlineCase } from "@/lib/outcomes";
import { isRehearsal, writerOf } from "@/lib/provenance";
import { patchHref, recordHref } from "@/lib/tabs";
import { NAME, SOURCE, TAGLINE } from "@/lib/brand";
import { caseName, describeScenario, modeWords, scenarioFacts, spell } from "@/lib/words";
import { BreakItSection } from "./break-it";
import { DecisionBlock } from "./record/comparison";
import { LaneResult } from "./record/lane-result";
import { SpeedChart } from "./record/speed-chart";
import { RunBar } from "./run-bar";
import { RunStage } from "./stage/run-stage";
import { Excerpt, textFor } from "./stage/scenes";
import { Code, Loading, Nothing, Problem } from "./states";
import { TitleTeaser } from "./title/teaser";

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
          test={replayOf(workload.case_id)}
          patch={patchHref("/evidence", lane.id)}
        />
      ))}
    </div>
  );
}

const replayOf = (caseId: string) => recordHref("/evidence", { tab: "replay", case: caseId });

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
    lanesOf(view).slice(1).flatMap((l) => writerOf(view, l.id)?.match(/^Written by (.+)/)?.[1] ?? []),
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
        "The owner, in the form."
      ),
    ],
    [
      "Wrote the fixes",
      isRehearsal(view) ? (
        <>They were prepared in advance for this rehearsal. No coding agent took part in the run.</>
      ) : (
        <>
          {[...writers].join(" and ") || "Nobody yet"}, each fix in its own {mode.one}.{" "}
          {spec.mode === "sprites"
            ? "The agents never had the evaluator or its tests."
            : "The evaluator is a separate program, but local copies are not isolated from each other."}
          {spec.hypotheses.some((h) => h.replay) && " The champion's patch comes from an earlier run and was not written again."}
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
    <section aria-labelledby="who" className="page">
      <h2 id="who" className="figure text-head-l">
        Who did what
      </h2>
      <dl className="mt-6 border-b border-rule">
        {rows.map(([name, value]) => (
          <div
            key={name}
            className="grid grid-cols-1 gap-x-10 gap-y-1 border-t border-rule py-4 md:grid-cols-[15rem_minmax(0,1fr)]"
          >
            <dt className="figure text-head-s">{name}</dt>
            <dd className="max-w-[72ch]">{value}</dd>
          </div>
        ))}
      </dl>
      <p className="mt-2">
        <Link href="/evidence?tab=log" className="link link-alone">
          Read the log and the receipts
        </Link>
      </p>
    </section>
  );
}

export function Story({ report, children }: { report: DemoReport; children?: React.ReactNode }) {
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
        <section aria-labelledby="one-case" className="page">
          <h2 id="one-case" className="figure text-head-l">
            {workload.params.buyers === 1
              ? "One buyer"
              : `The same ${workload.params.buyers} buyers`}{" "}
            in {spell(lanes.length)} shops
          </h2>
          <p className="mt-3 max-w-[72ch]">{describeScenario(workload.params)}</p>
          <p className="mt-1 text-note text-dim">{scenarioFacts(workload.params)}</p>
          <div className="mt-6">
            <Lanes report={report} lanes={lanes} workload={workload} trial={start.trial} />
          </div>
          <p className="mt-2 flex flex-wrap items-center gap-x-4 text-dim">
            <span>
              One of {plural(comparison.cases.length, "test")}, trial {start.trial} of{" "}
              {view.spec.trials ?? 3}.
            </span>
            <Link className="link link-alone text-paper" href={replayOf(workload.case_id)}>
              See the others
            </Link>
          </p>
        </section>
      ) : (
        <div className="page">
          <Nothing title="This run holds no test results">
            <p>The rest of its record is still open to read.</p>
          </Nothing>
        </div>
      )}
      {broke && broken && (
        <section aria-labelledby="broke" className="page">
          <h2 id="broke" className="figure text-head-l">
            {broke.workload.params.restart_during_auth
              ? `Fix ${broken.tag} passed all ${planned} planned tests. Then the shop crashed.`
              : `Fix ${broken.tag} passed all ${planned} planned tests. Then came one that was not in the plan.`}
          </h2>
          <p className="mt-3 max-w-[72ch]">
            After the planned tests come scenarios the plan left out, chosen from what was tested so
            far. In this one, {lowerFirst(describeScenario(broke.workload.params))}
          </p>
          <p className="mt-1 text-note text-dim">{scenarioFacts(broke.workload.params)}</p>
          <div className="mt-6">
            <Lanes
              report={report}
              lanes={[broken, ...lanes.filter((l) => l.id !== "control" && l.id !== broken.id)]}
              workload={broke.workload}
              trial={broke.trial}
            />
          </div>
          <p className="mt-2">
            <Link className="link link-alone" href={replayOf(broke.workload.case_id)}>
              See every check for &ldquo;{caseName(broke.workload)}&rdquo;
            </Link>
          </p>
        </section>
      )}
      <div className={`page grid grid-cols-1 items-start gap-x-14 gap-y-12 lg:grid-cols-2`}>
        <div>
          <DecisionBlock view={view} comparison={comparison} />
          <p className="mt-6 flex flex-wrap gap-3">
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
            <p className="mt-2 text-dim">
              {winner.author}. {winner.patch?.lines_added} lines added,{" "}
              {winner.patch?.lines_removed} removed.{" "}
              <Link href={patchHref("/evidence", winner.id)} className="link link-alone text-paper">
                Read the whole patch
              </Link>
            </p>
          </div>
        ) : (
          <SpeedChart comparison={comparison} lanes={lanes} decision={view.decision ?? null} href={replayOf} />
        )}
      </div>
      {children}
      <WhoDidWhat report={report} />
    </div>
  );
}

const steps: [string, string][] = [
  ["Read the bug", "It reads one GitHub issue and plans rival fixes. Nothing runs until the owner approves the exact plan."],
  ["Fork the shop", "It saves one computer with the broken shop on it, then forks that computer once for each fix."],
  ["Write the fixes", "A coding agent writes each fix in its own fork. It never gets the evaluator or its tests."],
  ["Try to break them", "A separate evaluator sends every fix the same rush, then tries cases the plan left out."],
];

function Welcome() {
  return (
    <div className="page pt-10 pb-16 lg:pt-16">
      <h1 className="hero figure">{TAGLINE}</h1>
      <p className="mt-6 max-w-[60ch] text-lead">
        {NAME} takes one bug, forks one saved computer for every possible fix, and has a coding
        agent write each fix in its own fork. Then a separate evaluator runs the same tests on all
        of them.
      </p>
      <p className="mt-8 flex flex-wrap gap-3">
        <a href="#break" className="button button-main">
          Try to break a fix
        </a>
        <a href={SOURCE} className="button">
          Read the source code
        </a>
      </p>
      <ol className="mt-14 grid grid-cols-1 gap-x-10 gap-y-8 sm:grid-cols-2 lg:grid-cols-4">
        {steps.map(([name, text], i) => (
          <li key={name} className="border-t border-edge pt-4">
            <p className="figure text-head-s">
              <span className="mr-3 text-dim">{i + 1}</span>
              {name}
            </p>
            <p className="mt-2 max-w-[44ch] text-dim">{text}</p>
          </li>
        ))}
      </ol>
    </div>
  );
}

export function Home() {
  const { data, error, loading, reload } = useLoad("demo", api.demo);
  if (data)
    return (
      <>
        <RunBar view={data.experiment} recordedAt={data.recorded_at} />
        <Story report={data}>
          <div>
            <BreakItSection />
            <TitleTeaser />
          </div>
        </Story>
      </>
    );
  if (loading)
    return (
      <div className="page min-h-screen">
        <Loading what="the recorded run" />
      </div>
    );
  return (
    <>
      <Welcome />
      <div className="page pb-20">
        {error?.status === 404 && (
          <Nothing title="No run has been published yet">
            <p>
              When the owner publishes a finished experiment, it opens here with all of its evidence.
            </p>
          </Nothing>
        )}
        {error && error.status !== 404 && <Problem error={error} retry={reload} />}
      </div>
      <div className="pb-24">
        <BreakItSection />
      </div>
    </>
  );
}
