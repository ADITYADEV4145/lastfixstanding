import type { ExperimentView } from "@/api/types";
import { describeObjective } from "@/lib/decision";
import { formatMoment, formatSeconds, plainText, plural, sentence } from "@/lib/format";
import { lanesOf } from "@/lib/lanes";
import { isRehearsal } from "@/lib/provenance";
import { describeScenario, invariantWords, modeWords, scenarioFacts, spell } from "@/lib/words";
import { LaneTag } from "../glyphs";
import { Code, Facts, Heading, Nothing } from "../states";

export function allowanceOf(view: ExperimentView): string[] {
  const words = modeWords[view.spec.mode];
  const { budget, hypotheses, trials, initial_cases, allowed_paths } = view.spec;
  const list = [
    `Keep up to ${plural(budget?.max_live_sandboxes ?? 3, words.one, words.many)} alive at a time, the saved one included.`,
    ...(isRehearsal(view)
      ? [
          `Use ${plural(hypotheses.length, "fix", "fixes")} prepared in advance. No coding agent runs.`,
          `Accept changes only in ${allowed_paths.join(", ")}.`,
        ]
      : [
          `Let a coding agent write ${plural(hypotheses.length, "fix", "fixes")}, with up to ${formatSeconds(
            budget?.per_worker_seconds ?? 300,
          )} for each.`,
          `Let the agents change only ${allowed_paths.join(", ")}.`,
        ]),
    `Run ${plural(initial_cases.length, "planned test")} ${plural(trials, "time")} each on every timeline, then scenarios the plan leaves out, then the held-out tests.`,
    `Stop after ${formatSeconds(budget?.wall_clock_seconds ?? 900)} in total.`,
  ];
  const usd = budget?.max_model_usd ?? 0;
  list.push(
    usd > 0
      ? `Spend up to $${usd.toFixed(2)} on model calls.`
      : "Spend nothing on model calls that are billed by use.",
  );
  return list;
}

export function PlanView({ view, children }: { view: ExperimentView; children?: React.ReactNode }) {
  const { spec, approval } = view;
  const lanes = lanesOf(view).filter((l) => l.hypothesis);
  return (
    <div className="grid grid-cols-1 gap-x-14 gap-y-16 lg:grid-cols-[minmax(0,1fr)_22rem]">
      <div className="min-w-0 space-y-16">
        <section aria-labelledby="goal">
          <Heading id="goal">Goal</Heading>
          <p className="max-w-[68ch] whitespace-pre-wrap">{spec.goal}</p>
        </section>

        {spec.issue ? (
          <section aria-labelledby="issue">
            <Heading id="issue">The bug</Heading>
            <blockquote className="max-w-[68ch] pl-6">
              <p className="font-bold">{spec.issue.title}</p>
              {spec.issue.body && <p className="mt-2 whitespace-pre-wrap">{plainText(spec.issue.body)}</p>}
            </blockquote>
            <p className="mt-3 pl-6 text-note text-dim">
              Issue {spec.issue.number} in {spec.issue.repo_owner}/{spec.issue.repo_name},{" "}
              {spec.issue.source === "sprites_connector"
                ? "read through the Sprites GitHub connector."
                : "read from a local file, not from GitHub."}
            </p>
          </section>
        ) : (
          <Nothing title="No issue is attached to this plan" />
        )}

        <section aria-labelledby="fixes">
          <Heading id="fixes" note="The unpatched shop always runs beside them as timeline 0.">
            {sentence(spell(lanes.length))} possible {lanes.length === 1 ? "fix" : "fixes"}
          </Heading>
          <div className="border-b border-rule">
            {lanes.map((lane) => (
              <article key={lane.id} className="flex gap-4 border-t border-rule py-5">
                <LaneTag tag={lane.tag} tone={lane.tone} />
                <div className="max-w-[64ch] min-w-0 space-y-2">
                  <h3 className="font-bold">{lane.title}</h3>
                  <p>{lane.hypothesis?.approach}</p>
                  <p className="text-dim">
                    <strong className="text-paper">Why it might work.</strong>{" "}
                    {lane.hypothesis?.rationale}
                  </p>
                  <p className="text-dim">
                    <strong className="text-paper">How it differs.</strong>{" "}
                    {lane.hypothesis?.differs_by}
                  </p>
                  {(lane.hypothesis?.risks ?? []).length > 0 && (
                    <div className="text-dim">
                      <strong className="text-paper">Risks</strong>
                      <ul className="list-disc pl-5">
                        {(lane.hypothesis?.risks ?? []).map((risk) => (
                          <li key={risk}>{risk}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>
              </article>
            ))}
          </div>
        </section>

        <section aria-labelledby="must">
          <Heading id="must" note="A fix that breaks any one of these is out, however fast it is.">
            What every fix must satisfy
          </Heading>
          <ul className="grid grid-cols-1 gap-x-8 sm:grid-cols-2">
            {spec.constraints.map((c) => (
              <li key={c.constraint_id} className="border-t border-rule py-3">
                <span className="block font-bold">{invariantWords[c.invariant]}</span>
                <span className="text-note text-dim">
                  {c.description}
                  {c.provenance !== "built-in" && ` Source: ${c.provenance}`}
                </span>
              </li>
            ))}
          </ul>
        </section>

        <section aria-labelledby="cases">
          <Heading id="cases">Planned tests</Heading>
          <ul className="border-b border-rule">
            {spec.initial_cases.map((c) => (
              <li key={c.case_id} className="border-t border-rule py-3">
                <span className="block font-bold">{c.title}</span>
                <span className="block max-w-[68ch]">{describeScenario(c.params)}</span>
                <span className="block text-note text-dim">{scenarioFacts(c.params)}</span>
              </li>
            ))}
          </ul>
          <p className="mt-3 max-w-[68ch] text-note text-dim">
            More tests come from a held-out suite that was written before the fixes. They are not
            listed here. The plan holds their fingerprint, <Code>{spec.heldout_suite_digest}</Code>.
          </p>
        </section>

        <section aria-labelledby="win">
          <Heading id="win">How a winner is chosen</Heading>
          <p className="max-w-[68ch]">
            {describeObjective(
              spec.objective ?? {
                metric: "p95_latency_ms",
                direction: "minimize",
                unit: "ms",
                noise_floor_pct: 10,
              },
              spec.trials ?? 3,
            )}{" "}
            If no fix passes, there is no winner.
          </p>
        </section>
      </div>

      <aside className="space-y-6 lg:sticky lg:top-16 lg:self-start">
        <section aria-labelledby="allows" className="border border-edge p-5">
          <h2 id="allows" className="figure text-head-s">
            {approval ? "What was approved" : "What approval allows"}
          </h2>
          <ul className="mt-3 list-disc space-y-2 pl-5">
            {allowanceOf(view).map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
          <p className="mt-3 text-note text-dim">
            It does not allow merging, deploying or changing the original repository.
          </p>
          {approval && view.state !== "approved" && (
            <p className="mt-4 border-t border-rule pt-3 text-note">
              Approved by {approval.approved_by} on {formatMoment(approval.approved_at)}, for the
              plan with fingerprint <Code>{approval.spec_sha256}</Code>
            </p>
          )}
          {children}
        </section>
        <section aria-label="Pinned inputs" className="text-note">
          <Facts
            rows={[
              ["Commit", <Code key="c">{spec.base_commit}</Code>],
              ["Starting data", <Code key="f">{spec.fixture_id}</Code>],
              ["Packages", <Code key="l">{spec.lockfile_digest}</Code>],
              ["Evaluator", <Code key="e">{spec.evaluator_version}</Code>],
              ["Plan written by", spec.planner_model ?? "Model not reported"],
            ]}
          />
        </section>
      </aside>
    </div>
  );
}
