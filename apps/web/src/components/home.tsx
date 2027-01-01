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
import { SOURCE } from "@/lib/brand";
import { caseName, describeScenario, modeWords, scenarioFacts, spell } from "@/lib/words";
import { BreakItSection } from "./break-it";
import { Film } from "./film";
import { Figure, type Pose } from "./hero/art";
import { Hero } from "./hero/hero";
import { DecisionBlock } from "./record/comparison";
import { LaneResult } from "./record/lane-result";
import { SpeedChart } from "./record/speed-chart";
import { RealRun } from "./real-run";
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

/** The rehearsal behind the picture, as the evaluator scored it: planned, surprise and held-out tests. */
const rehearsal: [fix: string, pose: Pose, planned: string, surprise: string, heldOut: string | null, end: string][] = [
  ["Take stock, then pay", "dead", "7 of 7", "2 of 4", null, "Broke on a crash"],
  ["One till", "dead", "6 of 7", "3 of 4", null, "Broke with two servers"],
  ["Hold, then confirm", "win", "7 of 7", "4 of 4", "5 of 5", "Recommended"],
];

function Rehearsal() {
  return (
    <section aria-labelledby="rehearsal" className="page">
      <h2 id="rehearsal" className="figure text-head-l">
        A green test is not the end
      </h2>
      <p className="mt-3 max-w-[60ch] text-dim">
        The first fix passed every planned test. Then the judge tried something nobody had planned.
      </p>
      <ul className="mt-6 border-b border-rule">
        {rehearsal.map(([fix, pose, planned, surprise, heldOut, end]) => (
          <li
            key={fix}
            className="grid grid-cols-[4rem_minmax(0,1fr)] items-center gap-x-5 gap-y-2 border-t border-rule py-3 lg:grid-cols-[4rem_minmax(0,1fr)_auto_12rem]"
          >
            <Figure pose={pose} className="size-16" />
            <h3 className="figure text-head-m">{fix}</h3>
            <dl className="col-start-2 flex flex-wrap gap-x-8 gap-y-1 lg:col-start-auto">
              {[["Planned tests", planned], ["Surprise tests", surprise], ["Hidden tests", heldOut ?? "Not reached"]].map(
                ([name, value]) => (
                  <div key={name} className="min-w-[6.5rem]">
                    <dt className="text-note text-dim">{name}</dt>
                    <dd>{value}</dd>
                  </div>
                ),
              )}
            </dl>
            <p className="col-start-2 lg:col-start-auto">
              <span
                className={`inline-block rounded-sm px-2.5 py-1 font-semibold ${pose === "win" ? "bg-sun-soft text-paper" : "bg-fail-deep text-fail"}`}
              >
                {end}
              </span>
            </p>
          </li>
        ))}
      </ul>
      <p className="mt-3 text-note text-dim">
        Rehearsal on one computer, December 30, 2026, with fixes prepared in advance. No agent wrote these.
      </p>
    </section>
  );
}

const run = [
  "Reads the bug report",
  "Writes a plan",
  "Copies the saved shop to Sprites",
  "Writes a different fix in each",
  "Searches for a way to break them",
  "Hands you the last one standing",
];

const YourCall = () => (
  <section aria-labelledby="call" className="page grid grid-cols-1 items-center gap-x-20 gap-y-8 lg:grid-cols-[minmax(0,1fr)_30rem]">
    <div>
      <h2 id="call" className="figure text-head-xl">
        It does the work. You make the call.
      </h2>
      <p className="mt-5 max-w-[52ch] text-dim">
        Nothing starts until the owner approves the exact plan and its spending limit. At the end there is a winning
        patch and the evidence for it. It never merges anything.
      </p>
    </div>
    <ol aria-label="What happens in a run" className="card space-y-3 px-6 py-5">
      {run.map((name, i) => (
        <li key={name} className="flex items-center gap-3">
          <span
            aria-hidden="true"
            className={`grid size-6 shrink-0 place-items-center rounded-full text-note font-bold ${i === 1 ? "bg-sun" : "bg-raise"}`}
          >
            {i + 1}
          </span>
          {name}
          {i === 1 && <span className="ml-auto text-note text-dim">Waits for your OK</span>}
        </li>
      ))}
    </ol>
  </section>
);

export function Home() {
  const { data, error, loading, reload } = useLoad("demo", api.demo);
  return (
    <>
      <Hero>
        {data && (
          <a href="#run" className="button button-main">
            Watch the recorded run
          </a>
        )}
        <a href="#break" className={`button ${data ? "" : "button-main"}`}>
          Try to break a fix
        </a>
        {!data && (
          <a href={SOURCE} className="button">
            Read the source code
          </a>
        )}
      </Hero>
      <div className="pt-20">
        <Film />
      </div>
      {data && (
        <div id="run" className="mt-20 scroll-mt-4">
          <RunBar view={data.experiment} recordedAt={data.recorded_at} />
          <Story report={data}>
            <div>
              <BreakItSection />
              <TitleTeaser />
            </div>
          </Story>
        </div>
      )}
      {loading && (
        <div className="page min-h-screen">
          <Loading what="the recorded run" />
        </div>
      )}
      {!data && !loading && (
        <div className="space-y-24 pt-24 pb-24">
          <RealRun />
          <Rehearsal />
          <BreakItSection />
          <YourCall />
          <div className="page">
            {error?.status === 404 && (
              <Nothing title="No run has been published yet">
                <p>When the owner publishes a finished experiment, it opens here with all of its evidence.</p>
              </Nothing>
            )}
            {error && error.status !== 404 && <Problem error={error} retry={reload} />}
          </div>
        </div>
      )}
    </>
  );
}
