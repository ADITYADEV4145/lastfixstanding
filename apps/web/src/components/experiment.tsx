"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useState } from "react";
import { api, type ApiError, toApiError } from "@/api/client";
import type { StreamStatus } from "@/api/events";
import type { ExperimentView } from "@/api/types";
import { useExperiment } from "@/hooks/use-experiment";
import { useLoad } from "@/hooks/use-load";
import { runKey } from "@/lib/run-key";
import { experimentStateWords, isTerminal, modeWords } from "@/lib/words";
import { Record, titleOf } from "./record/record";
import { RehearsalNote } from "./run-bar";
import { Code, Loading, Nothing, Problem } from "./states";

const streamWords: { [key in StreamStatus]: string } = {
  connecting: "Connecting to live updates",
  live: "Live",
  reconnecting: "Reconnecting. What you see may be out of date",
  ended: "Finished, no more updates",
  stopped: "Live updates are off",
};

function Stream({ status }: { status: StreamStatus }) {
  return (
    <p role="status" className="flex items-center gap-2 text-sm">
      <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true">
        {status === "reconnecting" ? (
          <path d="M6 1 11.2 10.5H.8z" fill="var(--color-hold)" />
        ) : (
          <circle
            cx="6"
            cy="6"
            r="4.5"
            fill={status === "live" ? "var(--color-pass)" : "none"}
            stroke={status === "live" ? "var(--color-pass)" : "var(--color-edge)"}
            strokeWidth="1.5"
          />
        )}
      </svg>
      {streamWords[status]}
    </p>
  );
}

function ApprovePlan({
  view,
  onApproved,
}: {
  view: ExperimentView;
  onApproved: (view: ExperimentView) => void;
}) {
  const id = view.spec.experiment_id ?? "";
  const digest = useLoad(`digest-${id}`, (signal) => api.digest(id, signal));
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  if (view.state !== "approval_required") return null;
  const approve = async (sha: string) => {
    setBusy(true);
    setError(null);
    try {
      onApproved(await api.approve(id, sha));
    } catch (e) {
      setError(toApiError(e));
      digest.reload();
    } finally {
      setBusy(false);
    }
  };
  const sha = digest.data?.spec_sha256;
  return (
    <div className="mt-5 space-y-3 border-t border-rule pt-4">
      {digest.error && <Problem error={digest.error} retry={digest.reload} />}
      <button
        type="button"
        className="button button-main w-full"
        disabled={!sha || busy}
        onClick={() => sha && approve(sha)}
      >
        {busy ? "Approving…" : "Approve this plan"}
      </button>
      {sha && (
        <p className="text-sm text-dim">
          You approve exactly this plan, fingerprint <Code>{sha}</Code>. Any change needs a new
          approval.
        </p>
      )}
      {error && <Problem error={error} />}
    </div>
  );
}

function Controls({
  view,
  onChange,
}: {
  view: ExperimentView;
  onChange: (view: ExperimentView) => void;
}) {
  const id = view.spec.experiment_id ?? "";
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const act = async (call: () => Promise<ExperimentView>) => {
    setBusy(true);
    setError(null);
    try {
      onChange(await call());
      setAsking(false);
    } catch (e) {
      setError(toApiError(e));
    } finally {
      setBusy(false);
    }
  };
  if (isTerminal(view.state)) return null;
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-3">
        {view.state === "approved" && !view.cancel_requested && (
          <button
            type="button"
            className="button button-main"
            disabled={busy}
            onClick={() => act(() => api.run(id, runKey(id)))}
          >
            {busy && !asking ? "Starting…" : "Start the experiment"}
          </button>
        )}
        {view.cancel_requested ? (
          <p role="status" className="font-bold">
            Stopping. Waiting for the running work to end.
          </p>
        ) : asking ? (
          <div role="group" aria-label="Cancel this experiment?" className="flex flex-wrap items-center gap-3">
            <p>Stop the work and remove its computers? Results so far are kept.</p>
            <button
              type="button"
              className="button button-stop"
              disabled={busy}
              onClick={() => act(() => api.cancel(id))}
            >
              {busy ? "Cancelling…" : "Cancel the experiment"}
            </button>
            <button type="button" className="button" onClick={() => setAsking(false)}>
              Keep going
            </button>
          </div>
        ) : (
          <button type="button" className="button" onClick={() => setAsking(true)}>
            Cancel…
          </button>
        )}
      </div>
      {error && <Problem error={error} />}
    </div>
  );
}

function Live({ id }: { id: string }) {
  const { view, comparison, events, stream, error, refresh, replace } = useExperiment(id);
  const capabilities = useLoad("capabilities", api.capabilities);
  const box = capabilities.data?.items.find((i) => i.name === "box");
  if (!view)
    return error ? (
      <Problem error={error} retry={() => void refresh()} />
    ) : (
      <Loading what="the experiment" />
    );
  return (
    <>
      <RehearsalNote view={view} />
      <div className="mb-6 flex flex-wrap items-start justify-between gap-x-10 gap-y-4">
        <div className="min-w-0">
          <p className="text-sm text-dim">
            {modeWords[view.spec.mode].place}. <span className="text-paper">{experimentStateWords[view.state]}</span>
          </p>
          <h1 className="figure mt-1 text-[clamp(2rem,5vw,3rem)]">{titleOf(view)}</h1>
          <div className="mt-2">
            <Stream status={stream} />
          </div>
        </div>
        <Controls view={view} onChange={replace} />
      </div>
      {error && (
        <div className="mb-6">
          <Problem error={error} retry={() => void refresh()} />
        </div>
      )}
      {view.error && (
        <div role="alert" className="mb-6 max-w-3xl border-l-4 border-fail bg-panel px-5 py-4">
          <p className="font-bold">
            {view.state === "failed" ? "The experiment failed" : "The server reported a problem"}
          </p>
          <p className="mt-1">{view.error}</p>
        </div>
      )}
      <Record
        base="/experiment"
        id={id}
        view={view}
        comparison={comparison}
        events={events}
        owner
        canExport={
          (box?.state === "tested" || box?.state === "connected") && Boolean(view.decision)
        }
        planAction={<ApprovePlan view={view} onApproved={replace} />}
      />
    </>
  );
}

export function Experiment() {
  const id = useSearchParams().get("id");
  if (!id)
    return (
      <Nothing title="No experiment was chosen">
        <p>
          Pick one from <Link href="/workspace">your experiments</Link>.
        </p>
      </Nothing>
    );
  return <Live key={id} id={id} />;
}
