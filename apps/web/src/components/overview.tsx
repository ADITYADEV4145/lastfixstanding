import Link from "next/link";
import type { ExperimentState, ExperimentView } from "@/api/types";
import { headlineOf } from "@/lib/decision";
import { lanesOf } from "@/lib/lanes";
import { isRehearsal } from "@/lib/provenance";
import { recordHref } from "@/lib/tabs";
import { experimentStateWords, isTerminal } from "@/lib/words";
import { Figure } from "./hero/art";
import { titleOf } from "./record/record";

const jobs: [name: string, states: ExperimentState[]][] = [
  ["Write the plan", ["draft"]],
  ["Get your approval", ["approval_required", "approved"]],
  ["Save the shop on one computer", ["preparing", "checkpointed"]],
  ["Write a fix in every copy", ["running"]],
  ["Search for a way to break them", ["evaluating"]],
  ["Hand you the last one standing", ["deciding"]],
];

const words = { done: "Done", now: "In progress", waiting: "Waiting" };

/** What the agent does, in order. The shape follows Agent Todo List by starc007 on 21st.dev. */
function Jobs({ state }: { state: ExperimentState }) {
  const now = state === "completed" ? jobs.length : jobs.findIndex(([, states]) => states.includes(state));
  return (
    <section aria-labelledby="jobs" className="card px-6 py-5">
      <div className="flex items-baseline justify-between">
        <h2 id="jobs" className="font-bold">
          What the agent is doing
        </h2>
        <p className="text-note text-dim">
          {Math.max(now, 0)} of {jobs.length} done
        </p>
      </div>
      <ol className="mt-2">
        {jobs.map(([name], i) => {
          const at = i < now ? "done" : i === now ? "now" : "waiting";
          return (
            <li key={name} className={`flex min-h-9 items-center gap-3 ${at === "now" ? "font-semibold" : "text-dim"}`}>
              <svg
                viewBox="0 0 24 24"
                width="21"
                height="21"
                role="img"
                aria-label={words[at]}
                fill="none"
                stroke={at === "waiting" ? "var(--color-edge)" : "var(--color-blue)"}
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                className="shrink-0"
              >
                {at === "now" ? (
                  <>
                    <circle cx="12" cy="12" r="9" opacity=".25" />
                    <path d="M12 3a9 9 0 1 1-8.6 6.4" className="origin-center motion-safe:animate-spin" />
                  </>
                ) : (
                  <circle cx="12" cy="12" r="9" strokeDasharray={at === "waiting" ? "2 3.6" : undefined} />
                )}
                {at === "done" && <path d="m7.5 12.2 3 3 6.2-6.4" />}
              </svg>
              {name}
            </li>
          );
        })}
      </ol>
    </section>
  );
}

/** The run that needs the owner, or the newest one, in front of the list of all of them. */
export function Overview({ experiments }: { experiments: ExperimentView[] }) {
  const newest = [...experiments].sort((a, b) => (b.spec.created_at ?? "").localeCompare(a.spec.created_at ?? ""));
  const live = newest.find((e) => !isTerminal(e.state));
  const view = live ?? newest[0];
  if (!view) return null;
  const outcomes = experiments.map((e) => e.decision?.outcome);
  const count = (...wanted: string[]) => outcomes.filter((o) => o && wanted.includes(o)).length;
  const facts: [string, number][] = [
    ["Experiments", experiments.length],
    ["Fixes tried", experiments.reduce((sum, e) => sum + lanesOf(e).length - 1, 0)],
    ["Ended with a winner", count("recommended")],
    ["No fix survived", count("no_winner")],
  ];
  const href = recordHref("/experiment", { id: view.spec.experiment_id ?? "" });
  return (
    <div className="grid grid-cols-1 gap-5 lg:grid-cols-[minmax(0,1fr)_22rem]">
      <section aria-labelledby="now" className="card flex flex-col px-6 py-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0 flex-1 basis-64">
            <p className="font-semibold text-blue">
              {live ? experimentStateWords[view.state] : "Latest result"}
              {isRehearsal(view) && <span className="text-hold">, rehearsal</span>}
            </p>
            <h2 id="now" className="figure mt-1 text-head-m">
              {headlineOf(view)?.title ?? titleOf(view)}
            </h2>
          </div>
          <Link href={href} className="button">
            {view.state === "approval_required" ? "Read the plan" : "Open it"}
          </Link>
        </div>
        <ul className="mt-4">
          {lanesOf(view).slice(1).map((lane) => {
            const won = view.decision?.recommended_candidate === lane.id;
            return (
              <li key={lane.id} className="flex items-center gap-4 border-t border-rule py-2">
                <Figure pose={won ? "win" : view.state === "running" ? "type" : "calm"} />
                <span className="min-w-0 font-semibold">{lane.title}</span>
                {won && <span className="ml-auto rounded-sm bg-sun-soft px-2.5 py-0.5 font-semibold">Recommended</span>}
              </li>
            );
          })}
        </ul>
      </section>
      {live || view.state === "completed" ? (
        <Jobs state={view.state} />
      ) : (
        <div className="card grid place-items-center p-6">
          <Figure pose="dead" className="size-44" />
        </div>
      )}
      <dl className="card grid grid-cols-2 lg:col-span-2 lg:grid-cols-4">
        {facts.map(([name, value], i) => (
          <div
            key={name}
            className={`border-rule px-6 py-4 ${i % 2 ? "border-l" : ""} ${i > 1 ? "max-lg:border-t" : ""} ${i === 2 ? "lg:border-l" : ""}`}
          >
            <dt className="text-note text-dim">{name}</dt>
            <dd className="text-head-m font-semibold">{value}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}
