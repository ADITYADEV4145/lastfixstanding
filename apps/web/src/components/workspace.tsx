"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { type FormEvent, useState } from "react";
import { api, type ApiError, toApiError } from "@/api/client";
import type { Capabilities, ExperimentView, IssueRef, Project } from "@/api/types";
import { useLoad } from "@/hooks/use-load";
import { NAME } from "@/lib/brand";
import { headlineOf } from "@/lib/decision";
import { formatMoment, plainText } from "@/lib/format";
import { isRehearsal } from "@/lib/provenance";
import { recordHref } from "@/lib/tabs";
import { capabilityWords, connectionWords, experimentStateWords, isTerminal } from "@/lib/words";
import { Challenges } from "./challenges";
import { VerdictGlyph } from "./glyphs";
import { Labelled, Limits, startingBudget } from "./limits";
import { SketchOf } from "./lines/sketch";
import { Overview } from "./overview";
import { titleOf } from "./record/record";
import { Heading, Loading, Nothing, Problem } from "./states";

const connectionGlyph = {
  not_configured: "unsupported",
  connected: "unknown",
  tested: "pass",
  restricted: "infra_error",
  failed: "fail",
} as const;

const modeNow = {
  sprites: "New experiments run on Fly.io Sprites.",
  local: "New experiments run in local copies on this machine, with no isolation between them.",
  fake: "This server is a test double. Nothing it starts is real.",
};

const Connection = ({ item }: { item: Capabilities["items"][number] }) => (
  <li className="flex gap-3 border-t border-rule py-3">
    <span className="mt-1">
      <VerdictGlyph verdict={connectionGlyph[item.state]} />
    </span>
    <div className="min-w-0">
      <p>
        <strong>{capabilityWords[item.name].name}</strong>, {connectionWords[item.state].toLowerCase()}
      </p>
      <p className="text-note text-dim">{capabilityWords[item.name].purpose}</p>
      {item.detail && <p className="text-note text-dim">{item.detail}</p>}
    </div>
  </li>
);

/** An experiment runs without these, so leaving one out is not a problem to show first. */
const optional = new Set<string>(["box", "pinecone", "deepgram", "workos"]);

function Connections({ capabilities }: { capabilities: Capabilities }) {
  const unused = capabilities.items.filter((i) => i.state === "not_configured" && optional.has(i.name));
  const used = capabilities.items.filter((i) => !unused.includes(i));
  return (
    <section aria-labelledby="connections">
      <Heading id="connections" note={modeNow[capabilities.mode]}>
        Connections
      </Heading>
      <ul className="border-b border-rule">
        {used.map((item) => (
          <Connection key={item.name} item={item} />
        ))}
      </ul>
      {unused.length > 0 && (
        <details>
          <summary className="flex min-h-12 items-center text-dim">Optional, not in use: {unused.length}</summary>
          <ul>
            {unused.map((item) => (
              <Connection key={item.name} item={item} />
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}

const signs = { pass: "pass", hold: "unknown", fail: "fail", none: null } as const;
const SHOWN = 8;

function ExperimentList({ experiments }: { experiments: ExperimentView[] }) {
  const [all, setAll] = useState(false);
  if (experiments.length === 0)
    return (
      <Nothing title="No experiments yet">
        <p>Describe a bug below and {NAME} will write a plan for you to approve.</p>
      </Nothing>
    );
  const newest = [...experiments].sort((a, b) =>
    (b.spec.created_at ?? "").localeCompare(a.spec.created_at ?? ""),
  );
  return (
    <>
      <ul className="border-b border-rule">
        {newest.slice(0, all ? undefined : SHOWN).map((view) => {
          const id = view.spec.experiment_id ?? "";
          const headline = headlineOf(view);
          const sign = headline && signs[headline.tone];
          return (
            <li key={id} className="border-t border-rule">
              <Link
                href={recordHref("/experiment", { id })}
                className="-mx-3 grid grid-cols-1 items-center gap-x-6 gap-y-2 px-3 py-3 hover:bg-panel md:min-h-16 md:grid-cols-[minmax(0,1.15fr)_minmax(0,1fr)_11rem]"
              >
                <span className="grid grid-cols-[1rem_minmax(0,1fr)] items-start gap-x-3 leading-5 font-bold">
                  <span className="mt-0.5">
                    {sign ? <VerdictGlyph verdict={sign} /> : <Waiting live={!isTerminal(view.state)} />}
                  </span>
                  {headline?.title ?? experimentStateWords[view.state]}
                </span>
                <span className="block pl-7 text-note text-dim md:pl-0">
                  <span className="block">{titleOf(view)}</span>
                  <span className="block">
                    {formatMoment(view.spec.created_at)}
                    {isRehearsal(view) && <span className="text-hold">, rehearsal</span>}
                  </span>
                </span>
                <span className="block pl-7 md:pl-0">
                  <SketchOf view={view} />
                </span>
              </Link>
            </li>
          );
        })}
      </ul>
      {newest.length > SHOWN && !all && (
        <button type="button" className="link link-alone" onClick={() => setAll(true)}>
          Show all {newest.length}
        </button>
      )}
    </>
  );
}

const Waiting = ({ live }: { live: boolean }) => (
  <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true" className="block">
    <circle cx="8" cy="8" r="5.5" fill={live ? "var(--color-paper)" : "none"} stroke="var(--color-edge)" strokeWidth="1.5" />
  </svg>
);

function AddProject({ onAdded }: { onAdded: (project: Project) => void }) {
  const [form, setForm] = useState({ repo_owner: "", repo_name: "", allowed_revision: "" });
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const field = (name: keyof typeof form) => ({
    className: "field",
    required: true,
    value: form[name],
    autoCapitalize: "none",
    spellCheck: false,
    onChange: (e: React.ChangeEvent<HTMLInputElement>) =>
      setForm({ ...form, [name]: e.target.value.trim() }),
  });
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      onAdded(await api.createProject(form));
    } catch (e) {
      setError(toApiError(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <form onSubmit={submit} className="space-y-4 border border-rule p-4">
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <Labelled label="GitHub owner">
          <input {...field("repo_owner")} pattern="[A-Za-z0-9\-]{1,39}" />
        </Labelled>
        <Labelled label="Repository">
          <input {...field("repo_name")} pattern="[A-Za-z0-9._\-]{1,100}" />
        </Labelled>
      </div>
      <Labelled label="Commit" hint="The full 40 characters. Every fork starts from this commit.">
        <input
          {...field("allowed_revision")}
          className="field font-mono text-note"
          pattern="[0-9a-f]{40}"
          title="40 characters, 0 to 9 and a to f"
        />
      </Labelled>
      {error && <Problem error={error} />}
      <button type="submit" className="button" disabled={busy}>
        {busy ? "Adding…" : "Add project"}
      </button>
    </form>
  );
}

function NewExperiment({ projects, onProject }: { projects: Project[]; onProject: () => void }) {
  const router = useRouter();
  const [chosen, setChosen] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [number, setNumber] = useState("");
  const [issue, setIssue] = useState<IssueRef | null>(null);
  const [goal, setGoal] = useState("");
  const [budget, setBudget] = useState(startingBudget);
  const [busy, setBusy] = useState<"issue" | "plan" | null>(null);
  const [error, setError] = useState<ApiError | null>(null);

  const project = projects.find((p) => p.project_id === chosen) ?? projects[0];
  const projectId = project?.project_id;

  const readIssue = async () => {
    if (!projectId) return;
    setBusy("issue");
    setError(null);
    try {
      const found = await api.importIssue(projectId, Number(number));
      setIssue(found);
    } catch (e) {
      setIssue(null);
      setError(toApiError(e));
    } finally {
      setBusy(null);
    }
  };

  const plan = async (event: FormEvent) => {
    event.preventDefault();
    if (!projectId) return;
    setBusy("plan");
    setError(null);
    try {
      const view = await api.plan({
        project_id: projectId,
        goal,
        issue_number: issue?.number ?? null,
        budget,
      });
      router.push(recordHref("/experiment", { id: view.spec.experiment_id, tab: "plan" }));
    } catch (e) {
      setError(toApiError(e));
      setBusy(null);
    }
  };

  if (!project || adding)
    return (
      <div className="space-y-4">
        <p className="text-dim">
          {project
            ? "Add another repository."
            : "First, say which repository the bug is in. In this version only the LastDrop shop can be tested."}
        </p>
        <AddProject
          onAdded={(added) => {
            setChosen(added.project_id ?? null);
            setAdding(false);
            onProject();
          }}
        />
        {project && (
          <button type="button" className="link min-h-11" onClick={() => setAdding(false)}>
            Keep the current project
          </button>
        )}
      </div>
    );

  return (
    <form onSubmit={plan} className="space-y-6">
      <div>
        <Labelled label="Project">
          <select
            className="field"
            value={projectId}
            onChange={(e) => {
              setChosen(e.target.value);
              setIssue(null);
            }}
          >
            {projects.map((p) => (
              <option key={p.project_id} value={p.project_id}>
                {p.repo_owner}/{p.repo_name} at {p.allowed_revision.slice(0, 10)}
              </option>
            ))}
          </select>
        </Labelled>
        <button type="button" className="link min-h-11 text-note" onClick={() => setAdding(true)}>
          Add another project
        </button>
      </div>

      <div className="flex items-end gap-3">
        <Labelled label="Issue number" hint="Optional">
          <input
            className="field"
            type="number"
            inputMode="numeric"
            min={1}
            value={number}
            onChange={(e) => {
              setNumber(e.target.value);
              setIssue(null);
            }}
          />
        </Labelled>
        <button
          type="button"
          className="button shrink-0"
          disabled={busy !== null || !/^[1-9]\d*$/.test(number)}
          onClick={readIssue}
        >
          {busy === "issue" ? "Reading…" : "Read issue"}
        </button>
      </div>
      {issue && (
        <blockquote role="status" className="pl-6">
          <p className="font-bold">{issue.title}</p>
          {issue.body && (
            <p className="mt-1 max-h-48 overflow-y-auto whitespace-pre-wrap text-dim">{plainText(issue.body)}</p>
          )}
          <p className="mt-2 text-note text-dim">
            Issue {issue.number},{" "}
            {issue.source === "sprites_connector"
              ? "read through the Sprites GitHub connector"
              : "read from a local file, not from GitHub"}
            .
          </p>
        </blockquote>
      )}

      <Labelled label="Goal" hint="What should be true when the bug is fixed?">
        <textarea
          className="field min-h-28"
          required
          minLength={8}
          maxLength={4000}
          placeholder="The last item is sold once, however many people click."
          value={goal}
          onChange={(e) => setGoal(e.target.value)}
        />
      </Labelled>

      <Limits budget={budget} onChange={setBudget} />

      {error && <Problem error={error} />}
      <div>
        <button type="submit" className="button button-main" disabled={busy !== null}>
          {busy === "plan" ? "Writing the plan…" : "Write a plan"}
        </button>
        <p className="mt-2 text-note text-dim">
          Nothing runs until you have read the plan and approved it.
        </p>
      </div>
    </form>
  );
}

export function Workspace() {
  const projects = useLoad("projects", api.projects);
  const experiments = useLoad("experiments", api.experiments);
  const capabilities = useLoad("capabilities", api.capabilities);
  const [known, setKnown] = useState<Project[]>([]);
  if (projects.data && projects.data !== known) setKnown(projects.data);
  return (
    <>
    {experiments.data && experiments.data.length > 0 && (
      <div className="mb-14">
        <Overview experiments={experiments.data} />
      </div>
    )}
    <div className="grid grid-cols-1 gap-x-14 gap-y-16 lg:grid-cols-[minmax(0,1fr)_20rem]">
      <div className="min-w-0 space-y-16">
        <section aria-labelledby="experiments">
          <div className="mb-5 flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
            <h1 id="experiments" className="figure text-head-l">
              Experiments
            </h1>
            <a href="#new" className="button whitespace-nowrap">
              Start with a bug
            </a>
          </div>
          {experiments.loading && <Loading what="experiments" />}
          {experiments.error && <Problem error={experiments.error} retry={experiments.reload} />}
          {experiments.data && <ExperimentList experiments={experiments.data} />}
        </section>
        <Challenges projects={projects.data ?? known} />
        <section aria-labelledby="new" className="max-w-2xl scroll-mt-16">
          <Heading id="new">Start with a bug</Heading>
          {projects.loading && known.length === 0 && <Loading what="projects" />}
          {projects.error && <Problem error={projects.error} retry={projects.reload} />}
          {(projects.data ?? (known.length ? known : null)) && (
            <NewExperiment projects={projects.data ?? known} onProject={projects.reload} />
          )}
        </section>
      </div>
      <div className="lg:pt-2">
        {capabilities.loading && <Loading what="connections" />}
        {capabilities.error && <Problem error={capabilities.error} retry={capabilities.reload} />}
        {capabilities.data && <Connections capabilities={capabilities.data} />}
      </div>
    </div>
    </>
  );
}

