"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { api, type ApiError, toApiError } from "@/api/client";
import type { StreamStatus } from "@/api/events";
import type { ExperimentView, ForkcastEvent } from "@/api/types";
import { useExperiment } from "@/hooks/use-experiment";
import { useLoad } from "@/hooks/use-load";
import { formatElapsed, formatTime } from "@/lib/format";
import { runSeconds } from "@/lib/replay";
import { runKey } from "@/lib/run-key";
import { experimentStateWords, isTerminal, modeWords } from "@/lib/words";
import { VerdictGlyph } from "./glyphs";
import { Record, RecordTitle } from "./record/record";
import { Bar, RehearsalLabel } from "./run-bar";
import { Code, Loading, Nothing, Problem } from "./states";

const streamWords: { [key in StreamStatus]: string } = {
  connecting: "Connecting",
  live: "Live",
  reconnecting: "Reconnecting, this may be out of date",
  ended: "Recorded",
  stopped: "Not live",
};

function Stream({ status }: { status: StreamStatus }) {
  return (
    <p role="status" className="flex items-center gap-2 font-bold">
      {status !== "ended" && (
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
      )}
      {streamWords[status]}
    </p>
  );
}

const unstarted = (view: ExperimentView) =>
  ["draft", "approval_required", "approved"].includes(view.state);

/** The strip of an experiment: whether it is live, what it is doing, and how to stop it. */
function LiveBar({
  view,
  events,
  stream,
  onChange,
}: {
  view: ExperimentView;
  events: ForkcastEvent[];
  stream: StreamStatus;
  onChange: (view: ExperimentView) => void;
}) {
  const id = view.spec.experiment_id ?? "";
  // The question belongs to one state. Once the experiment has moved on, it is closed.
  const [asked, setAsked] = useState<ExperimentView["state"] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const opener = useRef<HTMLButtonElement>(null);
  const asking = asked !== null && unstarted({ ...view, state: asked }) === unstarted(view) && (!unstarted(view) || asked === view.state);
  const close = () => {
    setAsked(null);
    setError(null);
    opener.current?.focus();
  };
  useEffect(() => {
    if (!asking) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      setAsked(null);
      opener.current?.focus();
    };
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  }, [asking]);
  const cancel = async () => {
    setBusy(true);
    setError(null);
    try {
      onChange(await api.cancel(id));
      setAsked(null);
    } catch (e) {
      setError(toApiError(e));
    } finally {
      setBusy(false);
    }
  };
  const seconds = runSeconds(events);
  const early = unstarted(view);
  const over = isTerminal(view.state);
  return (
    <Bar
      label="This experiment"
      below={
        asking && (
          <div className="border-t border-edge">
            <div
              role="group"
              aria-label={early ? "Drop this plan?" : "Cancel this experiment?"}
              className="page flex flex-wrap items-center gap-3 py-3 text-body"
            >
              <p className="mr-3">
                {early
                  ? "Drop this plan? Nothing has run yet."
                  : "Stop the work and remove its computers? Results so far are kept."}
              </p>
              <button type="button" className="button button-stop" disabled={busy} onClick={cancel}>
                {busy ? "One moment…" : early ? "Drop the plan" : "Cancel the experiment"}
              </button>
              <button type="button" className="button" onClick={close}>
                {early ? "Keep it" : "Keep going"}
              </button>
              {error && <Problem error={error} />}
            </div>
          </div>
        )
      }
    >
      <div className="flex flex-wrap items-center gap-x-5">
        <Stream status={stream} />
        <span>{view.cancel_requested && !over ? "Stopping, waiting for running work to end" : experimentStateWords[view.state]}</span>
        <span className="hidden text-dim sm:inline">{modeWords[view.spec.mode].place}</span>
        {seconds !== null && (
          <span className="text-dim tabular-nums">
            {formatElapsed(seconds)} {over ? "in all" : "so far"}
          </span>
        )}
      </div>
      <div className="flex items-center gap-x-5 max-lg:contents lg:ml-auto">
      <RehearsalLabel view={view} />
      {!over && !view.cancel_requested && (
        <button
          ref={opener}
          type="button"
          aria-expanded={asking}
          className="link min-h-11 max-lg:ml-auto"
          onClick={() => (asking ? close() : setAsked(view.state))}
        >
          Cancel
        </button>
      )}
      </div>
    </Bar>
  );
}

/** Approving and starting happen in one place, one after the other. */
function Permission({ view, onChange }: { view: ExperimentView; onChange: (view: ExperimentView) => void }) {
  const id = view.spec.experiment_id ?? "";
  const waiting = view.state === "approval_required";
  const digest = useLoad(waiting ? `digest-${id}` : null, (signal) => api.digest(id, signal));
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  if (view.cancel_requested || (!waiting && view.state !== "approved")) return null;
  const act = async (call: () => Promise<ExperimentView>) => {
    setBusy(true);
    setError(null);
    try {
      onChange(await call());
    } catch (e) {
      setError(toApiError(e));
      if (waiting) digest.reload();
    } finally {
      setBusy(false);
    }
  };
  const sha = digest.data?.spec_sha256;
  return (
    <div className="mt-4 space-y-3 border-t border-rule pt-4">
      {digest.error && <Problem error={digest.error} retry={digest.reload} />}
      {!waiting && (
        <p role="status" className="flex items-center gap-2 font-bold">
          <VerdictGlyph verdict="pass" />
          {view.approval ? `Approved ${formatTime(view.approval.approved_at)}` : "Approved"}
        </p>
      )}
      <button
        type="button"
        className="button button-main w-full"
        disabled={busy || (waiting && !sha)}
        onClick={() => {
          if (!waiting) void act(() => api.run(id, runKey(id)));
          else if (sha) void act(() => api.approve(id, sha));
        }}
      >
        {waiting ? (busy ? "Approving…" : "Approve this plan") : busy ? "Starting…" : "Start the experiment"}
      </button>
      {waiting && sha && (
        <p className="text-note text-dim">
          You approve exactly this plan, fingerprint <Code>{sha}</Code>. Any change needs a new
          approval.
        </p>
      )}
      {!waiting && <p className="text-note text-dim">This creates the computers. You can cancel at any time.</p>}
      {error && <Problem error={error} />}
    </div>
  );
}

function Live({ id }: { id: string }) {
  const { view, comparison, events, stream, error, refresh, replace } = useExperiment(id);
  const capabilities = useLoad("capabilities", api.capabilities);
  const box = capabilities.data?.items.find((i) => i.name === "box");
  if (!view)
    return (
      <div className="page pt-10 pb-20">
        {error ? <Problem error={error} retry={() => void refresh()} /> : <Loading what="the experiment" />}
      </div>
    );
  return (
    <>
      <LiveBar view={view} events={events} stream={stream} onChange={replace} />
      <div className="page pt-6 pb-20">
        {error && (
          <div className="mb-6">
            <Problem error={error} retry={() => void refresh()} />
          </div>
        )}
        <RecordTitle view={view} state={false} />
        <Record
          base="/experiment"
          id={id}
          view={view}
          comparison={comparison}
          events={events}
          owner
          canExport={(box?.state === "tested" || box?.state === "connected") && Boolean(view.decision)}
          planAction={<Permission view={view} onChange={replace} />}
        />
      </div>
    </>
  );
}

export function Experiment() {
  const id = useSearchParams().get("id");
  if (!id)
    return (
      <div className="page pt-10 pb-20">
        <Nothing title="No experiment was chosen">
          <p>
            Pick one from <Link href="/workspace">your experiments</Link>.
          </p>
        </Nothing>
      </div>
    );
  return <Live key={id} id={id} />;
}
