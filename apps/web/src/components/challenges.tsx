"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { api, type ApiError, toApiError } from "@/api/client";
import type { Challenge } from "@/api/types";
import type { Project } from "@/api/types";
import { useLoad } from "@/hooks/use-load";
import { formatMoment } from "@/lib/format";
import { recordHref } from "@/lib/tabs";
import { nameOf } from "@/lib/title";
import { Labelled, Limits, startingBudget } from "./limits";
import { Heading, Loading, Nothing, Problem } from "./states";

const takeFocus = (element: HTMLElement | null) => element?.focus();

function Waiting({
  challenge,
  ready,
  busy,
  onPlan,
  onDecline,
}: {
  challenge: Challenge;
  ready: boolean;
  busy: "plan" | "decline" | "other" | null;
  onPlan: () => void;
  onDecline: () => void;
}) {
  return (
    <>
      <p className="max-w-[68ch] [overflow-wrap:anywhere]">{challenge.text}</p>
      <p className="mt-1 text-note [overflow-wrap:anywhere] text-dim">
        {challenge.name ? `From ${challenge.name}` : "No name given"}, {formatMoment(challenge.at)}
      </p>
      <div className="mt-3 flex flex-wrap gap-3">
        <button type="button" className="button" disabled={!ready || busy !== null} onClick={onPlan}>
          {busy === "plan" ? "Writing the plan…" : "Plan this fight"}
        </button>
        <button type="button" className="button" disabled={busy !== null} onClick={onDecline}>
          {busy === "decline" ? "Declining…" : "Decline"}
        </button>
      </div>
    </>
  );
}

export function ChallengeList({ challenges, projects }: { challenges: Challenge[]; projects: Project[] }) {
  const router = useRouter();
  const title = useLoad("live-title", api.liveTitle);
  const [chosen, setChosen] = useState<string | null>(null);
  const [budget, setBudget] = useState(startingBudget);
  const [busy, setBusy] = useState<{ id: string; what: "plan" | "decline" } | null>(null);
  const [failed, setFailed] = useState<{ id: string; error: ApiError } | null>(null);
  const [declined, setDeclined] = useState<string[]>([]);
  const waiting = challenges.filter((c) => c.state === "waiting");
  const project = projects.find((p) => p.project_id === chosen) ?? projects[0];
  const projectId = project?.project_id;

  if (waiting.length === 0) return <Nothing title="No challenge is waiting" />;

  const act = async (id: string, what: "plan" | "decline") => {
    setBusy({ id, what });
    setFailed(null);
    try {
      if (what === "decline") {
        await api.declineChallenge(id);
        setDeclined((known) => [...known, id]);
      } else if (projectId) {
        const view = await api.planFight(id, { project_id: projectId, budget });
        router.push(recordHref("/experiment", { id: view.spec.experiment_id, tab: "plan" }));
        return;
      }
    } catch (e) {
      setFailed({ id, error: toApiError(e) });
    }
    setBusy(null);
  };

  const champion = title.data?.champion;
  return (
    <>
      <div className="mb-4 space-y-2">
        {title.data && (
          <p className="[overflow-wrap:anywhere]">
            {champion ? (
              <>
                The champion is &ldquo;{nameOf(champion.title, champion.rehearsal)}&rdquo;
                {champion.rehearsal && <span className="text-hold">, from a rehearsal</span>}.
              </>
            ) : (
              "No fix holds the title right now, so there is nobody to fight yet."
            )}
          </p>
        )}
        {title.error && <Problem error={title.error} retry={title.reload} />}
        {!project && (
          <p>
            <Link href="#new" className="link link-alone">
              Add a project
            </Link>{" "}
            before you plan a fight.
          </p>
        )}
      </div>
      {project && (
        <div className="mb-6 max-w-2xl space-y-4">
          {projects.length > 1 && (
            <Labelled label="Project for the fight">
              <select className="field" value={projectId} onChange={(e) => setChosen(e.target.value)}>
                {projects.map((p) => (
                  <option key={p.project_id} value={p.project_id}>
                    {p.repo_owner}/{p.repo_name} at {p.allowed_revision.slice(0, 10)}
                  </option>
                ))}
              </select>
            </Labelled>
          )}
          <Limits budget={budget} onChange={setBudget} fixed={["max_candidates"]} />
        </div>
      )}
      <ul className="border-b border-rule">
        {waiting.map((challenge) => {
          const id = challenge.challenge_id;
          return (
            <li key={id} className="border-t border-rule py-4">
              {declined.includes(id) ? (
                <p ref={takeFocus} tabIndex={-1} className="text-dim outline-none [overflow-wrap:anywhere]">
                  Declined: {challenge.text}
                </p>
              ) : (
                <Waiting
                  challenge={challenge}
                  ready={Boolean(projectId)}
                  busy={busy && (busy.id === id ? busy.what : "other")}
                  onPlan={() => act(id, "plan")}
                  onDecline={() => act(id, "decline")}
                />
              )}
              {failed?.id === id && (
                <div className="mt-4">
                  <Problem error={failed.error} />
                </div>
              )}
            </li>
          );
        })}
      </ul>
    </>
  );
}

export function Challenges({ projects }: { projects: Project[] }) {
  const { data, error, loading, reload } = useLoad("challenges", api.challenges);
  return (
    <section aria-labelledby="challenges">
      <Heading
        id="challenges"
        note="Fixes that visitors described for the title. Planning one writes a plan and runs nothing. You approve it on the next page."
      >
        Waiting challenges
      </Heading>
      {loading && <Loading what="challenges" />}
      {error && <Problem error={error} retry={reload} />}
      {data && <ChallengeList challenges={data} projects={projects} />}
    </section>
  );
}
