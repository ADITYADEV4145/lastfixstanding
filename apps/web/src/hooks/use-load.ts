"use client";

import { useCallback, useEffect, useState } from "react";
import { type ApiError, toApiError } from "@/api/client";

interface Settled<T> {
  key: string;
  data: T | null;
  error: ApiError | null;
}

export interface Loaded<T> {
  data: T | null;
  error: ApiError | null;
  loading: boolean;
  reload: () => void;
}

/** Loads once for each key. `load` must be stable for a given key; a null key loads nothing. */
export function useLoad<T>(
  key: string | null,
  load: (signal: AbortSignal) => Promise<T>,
): Loaded<T> {
  const [settled, setSettled] = useState<Settled<T> | null>(null);
  const [attempt, setAttempt] = useState(0);
  const current = key === null ? null : `${key}#${attempt}`;

  useEffect(() => {
    if (current === null) return;
    const controller = new AbortController();
    load(controller.signal).then(
      (data) => {
        if (!controller.signal.aborted) setSettled({ key: current, data, error: null });
      },
      (error: unknown) => {
        if (!controller.signal.aborted)
          setSettled({ key: current, data: null, error: toApiError(error) });
      },
    );
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the key stands for the loader
  }, [current]);

  const reload = useCallback(() => setAttempt((n) => n + 1), []);
  const ready = settled !== null && settled.key === current;
  return {
    data: ready ? settled.data : null,
    error: ready ? settled.error : null,
    loading: current !== null && !ready,
    reload,
  };
}
