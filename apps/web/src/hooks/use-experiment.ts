"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { openSource } from "#transport";
import { api, type ApiError, toApiError } from "@/api/client";
import { followEvents, mergeEvents, type StreamStatus } from "@/api/events";
import type {
  CandidateState,
  ComparisonView,
  ExperimentState,
  ExperimentView,
  ForkcastEvent,
} from "@/api/types";
import { experimentStateWords, isTerminal, timelineStateWords } from "@/lib/words";

export interface LiveExperiment {
  view: ExperimentView | null;
  comparison: ComparisonView | null;
  events: ForkcastEvent[];
  stream: StreamStatus;
  error: ApiError | null;
  refresh: () => Promise<void>;
  replace: (view: ExperimentView) => void;
}

/** Shows a state change at once. The refetch that follows is what counts. */
export function applyEvent(view: ExperimentView, event: ForkcastEvent): ExperimentView {
  const next = event.data?.state;
  if (typeof next !== "string") return view;
  if (event.type === "experiment.state" && Object.hasOwn(experimentStateWords, next))
    return { ...view, state: next as ExperimentState };
  if (event.type === "timeline.state" && event.timeline_id && Object.hasOwn(timelineStateWords, next))
    return {
      ...view,
      timelines: (view.timelines ?? []).map((t) =>
        t.timeline_id === event.timeline_id ? { ...t, state: next as CandidateState } : t,
      ),
    };
  return view;
}

const quiet = new Set<ForkcastEvent["type"]>(["worker.log"]);

export function useExperiment(id: string): LiveExperiment {
  const [view, setView] = useState<ExperimentView | null>(null);
  const [comparison, setComparison] = useState<ComparisonView | null>(null);
  const [events, setEvents] = useState<ForkcastEvent[]>([]);
  const [stream, setStream] = useState<StreamStatus>("connecting");
  const [error, setError] = useState<ApiError | null>(null);
  const latest = useRef(0);

  const refresh = useCallback(async () => {
    const turn = ++latest.current;
    try {
      const [nextView, nextComparison] = await Promise.all([
        api.experiment(id),
        api.comparison(id).catch((e: unknown) => {
          if (toApiError(e).offline) throw e;
          return null;
        }),
      ]);
      if (turn !== latest.current) return;
      setView(nextView);
      if (nextComparison) setComparison(nextComparison);
      setError(null);
    } catch (e) {
      if (turn === latest.current) setError(toApiError(e));
    }
  }, [id]);

  const known = view !== null;
  useEffect(() => {
    const first = setTimeout(() => void refresh(), 0);
    return () => clearTimeout(first);
  }, [refresh]);

  useEffect(() => {
    if (!known) return;
    let pending: ReturnType<typeof setTimeout> | null = null;
    const soon = () => {
      pending ??= setTimeout(() => {
        pending = null;
        void refresh();
      }, 400);
    };
    const stop = followEvents({
      url: `/api/experiments/${encodeURIComponent(id)}/events`,
      after: 0,
      open: openSource,
      onEvents: (incoming) => {
        setEvents((all) => mergeEvents(all, incoming));
        setView((v) => (v && !isTerminal(v.state) ? incoming.reduce(applyEvent, v) : v));
        if (incoming.some((e) => !quiet.has(e.type))) soon();
      },
      onStatus: (status) => {
        setStream(status);
        if (status === "ended") soon();
      },
    });
    return () => {
      stop();
      if (pending) clearTimeout(pending);
    };
  }, [id, known, refresh]);

  return { view, comparison, events, stream, error, refresh, replace: setView };
}
