"use client";

import { useCallback, useState } from "react";

/** The width of an element, measured before it is painted and again whenever it changes. */
export function useWidth(before: number): [number, (node: HTMLElement | null) => (() => void) | void] {
  const [width, setWidth] = useState(before);
  const watch = useCallback((node: HTMLElement | null) => {
    if (!node) return;
    const measure = () => setWidth(Math.round(node.getBoundingClientRect().width));
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(node);
    return () => observer.disconnect();
  }, []);
  return [width, watch];
}
