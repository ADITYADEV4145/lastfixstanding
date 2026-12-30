"use client";

import Link from "next/link";
import { type FormEvent, useState } from "react";
import { api } from "@/api/client";
import { useLoad } from "@/hooks/use-load";
import { plural } from "@/lib/format";
import { Failures, Matches } from "./matches";
import { Loading, Nothing, Problem } from "./states";

export function Memory() {
  const projects = useLoad("projects", api.projects);
  const [chosen, setChosen] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [asked, setAsked] = useState<{ project: string; q: string } | null>(null);
  const found = useLoad(asked && `${asked.project}/${asked.q}`, (signal) =>
    api.searchMemory(asked?.project ?? "", asked?.q ?? "", signal),
  );
  const project = projects.data?.find((p) => p.project_id === chosen) ?? projects.data?.[0];
  const kept = useLoad(project?.project_id ? `all/${project.project_id}` : null, (signal) =>
    api.memory(project?.project_id ?? "", signal),
  );
  const search = (event: FormEvent) => {
    event.preventDefault();
    if (project?.project_id) setAsked({ project: project.project_id, q: text.trim() });
  };
  return (
    <>
      <h1 className="figure text-[2.5rem]">Failure memory</h1>
      <p className="mt-3 mb-8 max-w-[68ch] text-dim">
        When the evaluator catches a fix breaking a rule, the failure is kept. Later experiments
        look here for cases worth trying again.
      </p>
      {projects.loading && <Loading what="projects" />}
      {projects.error && <Problem error={projects.error} retry={projects.reload} />}
      {projects.data?.length === 0 && (
        <Nothing title="There is nothing to search yet">
          <p>
            Failures belong to a project. <Link href="/workspace">Add a project</Link> first.
          </p>
        </Nothing>
      )}
      {project && (
        <form onSubmit={search} className="grid max-w-3xl grid-cols-1 items-end gap-4 sm:grid-cols-[14rem_minmax(0,1fr)_auto]">
          <label className="block min-w-0">
            <span className="mb-1.5 block font-bold">Project</span>
            <select
              className="field"
              value={project.project_id}
              onChange={(e) => setChosen(e.target.value)}
            >
              {projects.data?.map((p) => (
                <option key={p.project_id} value={p.project_id}>
                  {p.repo_owner}/{p.repo_name}
                </option>
              ))}
            </select>
          </label>
          <label className="block min-w-0">
            <span className="mb-1.5 block font-bold">What went wrong</span>
            <input
              className="field"
              type="search"
              required
              minLength={3}
              maxLength={500}
              placeholder="two orders for one request"
              value={text}
              onChange={(e) => setText(e.target.value)}
            />
          </label>
          <div className="flex gap-3">
            <button type="submit" className="button button-main">
              Search
            </button>
            {asked && (
              <button
                type="button"
                className="button"
                onClick={() => {
                  setAsked(null);
                  setText("");
                }}
              >
                Show all
              </button>
            )}
          </div>
        </form>
      )}
      <div className="mt-10" aria-live="polite">
        {!asked && kept.loading && <Loading what="failures" />}
        {!asked && kept.error && <Problem error={kept.error} retry={kept.reload} />}
        {!asked && kept.data?.length === 0 && (
          <Nothing title="Nothing has been remembered yet">
            <p>The first confirmed failure of an experiment shows up here.</p>
          </Nothing>
        )}
        {!asked && kept.data && kept.data.length > 0 && (
          <section aria-labelledby="kept">
            <h2 id="kept" className="figure mb-4 text-[1.75rem]">
              {plural(kept.data.length, "failure")} on record
            </h2>
            <Failures records={kept.data} />
          </section>
        )}
        {found.loading && <Loading what="matches" />}
        {found.error && <Problem error={found.error} retry={found.reload} />}
        {found.data?.length === 0 && (
          <Nothing title="No recorded failure matches that">
            <p>Try fewer words, or describe what the buyer saw.</p>
          </Nothing>
        )}
        {found.data && found.data.length > 0 && (
          <section aria-labelledby="found">
            <h2 id="found" className="figure mb-4 text-[1.75rem]">
              {plural(found.data.length, "match", "matches")}
            </h2>
            <Matches matches={found.data} />
          </section>
        )}
      </div>
    </>
  );
}
