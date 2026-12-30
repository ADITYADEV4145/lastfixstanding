"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { type Frame, stopsOf } from "@/lib/replay";
import { useMedia } from "./use-media";

export interface Player {
  /** Null while nothing is being replayed and the finished run is on show. */
  index: number | null;
  playing: boolean;
  ended: boolean;
  /** The visitor asked for less motion. */
  still: boolean;
  play: () => void;
  pause: () => void;
  step: (by: 1 | -1) => void;
  jump: (index: number) => void;
  skip: () => void;
  close: () => void;
}

const STILL = 5000;

export function useReplay(frames: Frame[]): Player {
  const still = useMedia("(prefers-reduced-motion: reduce)");
  const [index, setIndex] = useState<number | null>(null);
  const [playing, setPlaying] = useState(false);
  const stops = useMemo(() => stopsOf(frames), [frames]);
  const last = stops.at(-1) ?? 0;

  useEffect(() => {
    if (!playing || index === null || index >= last) return;
    const next = still ? (stops.find((s) => s > index) ?? last) : index + 1;
    const timer = setTimeout(
      () => {
        setIndex(next);
        if (next >= last) setPlaying(false);
      },
      still ? STILL : (frames[index]?.hold ?? 0),
    );
    return () => clearTimeout(timer);
  }, [playing, index, last, still, stops, frames]);

  const play = useCallback(() => {
    setIndex((i) => (i === null || i >= last ? (still ? (stops[0] ?? 0) : 0) : i));
    setPlaying(true);
  }, [last, still, stops]);

  const jump = useCallback((to: number) => {
    setPlaying(false);
    setIndex(to);
  }, []);

  const step = useCallback(
    (by: 1 | -1) => {
      setPlaying(false);
      setIndex((i) => {
        if (i === null) return by === 1 ? (stops[0] ?? 0) : null;
        const here = frames[i]?.scene.id;
        const other = (s: number) => frames[s]?.scene.id !== here;
        return by === 1
          ? (stops.find((s) => s > i && other(s)) ?? last)
          : (stops.findLast((s) => s < i && other(s)) ?? stops[0] ?? 0);
      });
    },
    [stops, last, frames],
  );

  return {
    index,
    playing: playing && index !== null && index < last,
    ended: index !== null && index >= last,
    still,
    play,
    pause: () => setPlaying(false),
    step,
    jump,
    skip: () => jump(last),
    close: () => {
      setPlaying(false);
      setIndex(null);
    },
  };
}
