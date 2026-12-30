"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { type FormEvent, useState } from "react";
import { api, type ApiError, toApiError } from "@/api/client";
import type { Budget, Capabilities, ExperimentView, IssueRef, Project } from "@/api/types";
import { useLoad } from "@/hooks/use-load";
import { headlineOf } from "@/lib/decision";
import { formatMoment, plainText } from "@/lib/format";
import { isRehearsal } from "@/lib/provenance";
import { recordHref } from "@/lib/tabs";
import { capabilityWords, connectionWords, experimentStateWords, modeWords } from "@/lib/words";
import { VerdictGlyph } from "./glyphs";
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

function Connections({ capabilities }: { capabilities: Capabilities }) {
  return (
    <section aria-labelledby="connections">
      <Heading id="connections" note={modeNow[capabilities.mode]}>
        Connections
      </Heading>
      <ul className="border-b border-rule">
        {capabilities.items.map((item) => (
          <li key={item.name} className="flex gap-3 border-t border-rule py-3">
            <span className="mt-1">
              <VerdictGlyph verdict={connectionGlyph[item.state]} />
            </span>
            <div className="min-w-0 text-sm">
              <p>
                <strong>{capabilityWords[item.name].name}</strong>, {connectionWords[item.state].toLowerCase()}
              </p>
              <p className="text-dim">{capabilityWords[item.name].purpose}</p>
              {item.detail && <p className="text-dim">{item.detail}</p>}
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

function ExperimentList({ experiments }: { experiments: ExperimentView[] }) {
  if (experiments.length === 0)
    return (
      <Nothing title="No experiments yet">
        <p>Describe a bug below and Forkcast will write a plan for you to approve.</p>
      </Nothing>
    );
  const newest = [...experiments].sort((a, b) =>
    (b.spec.created_at ?? "").localeCompare(a.spec.created_at ?? ""),
  );
  return (
    <ul className="border-b border-rule">
      {newest.map((view) => {
        const id = view.spec.experiment_id ?? "";
        const headline = view.decision ? headlineOf(view) : null;
        return (
          <li key={id} className="border-t border-rule">
            <Link href={recordHref("/experiment", { id })} className="block px-2 py-3 hover:bg-panel">
              <span className="block leading-snug font-bold">{titleOf(view)}</span>
              <span className="block">
                {headline?.title ?? experimentStateWords[view.state]}
              </span>
              <span className="block text-sm text-dim">
                {formatMoment(view.spec.created_at)}. {modeWords[view.spec.mode].place}
              </span>
              {isRehearsal(view) && (
                <span className="mt-1.5 inline-block bg-hold px-2 text-sm font-bold text-ink">
                  Rehearsal, patches written by hand
                </span>
              )}
            </Link>
          </li>
        );
      })}
    </ul>
  );
}

function Labelled({
  label,
  hint,
  children,
}: {
  label: string;
  hint?: string;
  children: React.ReactNode;
}) {
  return (
    <label className="block min-w-0">
      <span className="block font-bold">{label}</span>
      {hint && <span className="block text-sm text-dim">{hint}</span>}
      <span className="mt-1.5 block">{children}</span>
    </label>
  );
}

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
          className="field font-mono text-sm"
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

const startingBudget: Budget = {
  max_candidates: 2,
  max_refinement_rounds: 0,
  max_live_sandboxes: 3,
  max_concurrent_workers: 2,
  per_worker_seconds: 300,
  wall_clock_seconds: 900,
  max_model_usd: 0,
};

const limits: {
  key: keyof Budget;
  label: string;
  min: number;
  max: number;
  step?: string;
}[] = [
  { key: "max_candidates", label: "Fixes to try", min: 1, max: 3 },
  { key: "max_live_sandboxes", label: "Computers at once", min: 1, max: 8 },
  { key: "max_concurrent_workers", label: "Agents at once", min: 1, max: 3 },
  { key: "per_worker_seconds", label: "Seconds for each agent", min: 30, max: 580 },
  { key: "wall_clock_seconds", label: "Seconds in total", min: 60, max: 3600 },
  { key: "max_model_usd", label: "Model spending limit, US dollars", min: 0, max: 20, step: "0.01" },
];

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
      if (!goal) setGoal(found.title);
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
            : "First, say which repository the bug is in. In this version Forkcast can test the LastDrop shop and nothing else."}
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
        <button type="button" className="link min-h-11 text-sm" onClick={() => setAdding(true)}>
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
        <blockquote role="status" className="border-l-4 border-edge pl-4">
          <p className="font-bold">{issue.title}</p>
          {issue.body && (
            <p className="mt-1 max-h-48 overflow-y-auto whitespace-pre-wrap text-dim">{plainText(issue.body)}</p>
          )}
          <p className="mt-2 text-sm text-dim">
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
          value={goal}
          onChange={(e) => setGoal(e.target.value)}
        />
      </Labelled>

      <details className="border-y border-rule">
        <summary className="flex min-h-12 items-center font-bold">Limits</summary>
        <div className="grid grid-cols-1 gap-4 pt-1 pb-5 sm:grid-cols-2">
          {limits.map(({ key, label, min, max, step }) => (
            <Labelled key={key} label={label} hint={`${min} to ${max.toLocaleString("en-US")}`}>
              <input
                className="field"
                type="number"
                required
                min={min}
                max={max}
                step={step}
                value={budget[key]}
                onChange={(e) => setBudget({ ...budget, [key]: e.target.valueAsNumber || 0 })}
              />
            </Labelled>
          ))}
        </div>
      </details>

      {error && <Problem error={error} />}
      <div>
        <button type="submit" className="button button-main" disabled={busy !== null}>
          {busy === "plan" ? "Writing the plan…" : "Write a plan"}
        </button>
        <p className="mt-2 text-sm text-dim">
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
    <div className="grid grid-cols-1 gap-x-14 gap-y-14 lg:grid-cols-[minmax(0,1fr)_21rem]">
      <div className="min-w-0 space-y-14">
        <section aria-labelledby="experiments">
          <h1 id="experiments" className="figure mb-5 text-[2.5rem]">
            Experiments
          </h1>
          {experiments.loading && <Loading what="experiments" />}
          {experiments.error && <Problem error={experiments.error} retry={experiments.reload} />}
          {experiments.data && <ExperimentList experiments={experiments.data} />}
        </section>
        <section aria-labelledby="new" className="max-w-2xl">
          <Heading id="new">Start with a bug</Heading>
          {projects.loading && known.length === 0 && <Loading what="projects" />}
          {projects.error && <Problem error={projects.error} retry={projects.reload} />}
          {(projects.data ?? (known.length ? known : null)) && (
            <NewExperiment projects={projects.data ?? known} onProject={projects.reload} />
          )}
        </section>
      </div>
      <div>
        {capabilities.loading && <Loading what="connections" />}
        {capabilities.error && <Problem error={capabilities.error} retry={capabilities.reload} />}
        {capabilities.data && <Connections capabilities={capabilities.data} />}
      </div>
    </div>
  );
}

