import type { ForkcastEvent } from "./types";

export interface StreamSource {
  readyState: number;
  addEventListener(type: string, listener: (event: MessageEvent<string>) => void): void;
  close(): void;
}

export type StreamStatus = "connecting" | "live" | "reconnecting" | "ended" | "stopped";

interface StreamOptions {
  url: string;
  after: number;
  open: (url: string) => StreamSource;
  onEvents: (events: ForkcastEvent[]) => void;
  onStatus: (status: StreamStatus) => void;
  schedule?: (run: () => void, ms: number) => () => void;
}

const CLOSED = 2;
const MAX_DELAY = 15_000;

const timer = (run: () => void, ms: number) => {
  const handle = setTimeout(run, ms);
  return () => clearTimeout(handle);
};

function parse(raw: string): ForkcastEvent | null {
  try {
    const value: unknown = JSON.parse(raw);
    if (typeof value !== "object" || value === null || !("seq" in value)) return null;
    return typeof value.seq === "number" ? (value as ForkcastEvent) : null;
  } catch {
    return null;
  }
}

/**
 * The browser resumes a dropped EventSource by itself with Last-Event-ID, but gives up for good
 * after an HTTP error. This wrapper reopens it from the last event seen, drops repeats, and
 * reopens on a gap, because the server promises there are none.
 */
export function followEvents({
  url,
  after,
  open,
  onEvents,
  onStatus,
  schedule = timer,
}: StreamOptions): () => void {
  let last = after;
  let failures = 0;
  let source: StreamSource | null = null;
  let cancelTimer: (() => void) | null = null;
  let finished = false;

  const finish = (status: StreamStatus) => {
    finished = true;
    cancelTimer?.();
    source?.close();
    onStatus(status);
  };

  const reopen = () => {
    source?.close();
    source = null;
    onStatus("reconnecting");
    const delay = Math.min(MAX_DELAY, 1_000 * 2 ** failures);
    failures += 1;
    cancelTimer?.();
    cancelTimer = schedule(connect, delay);
  };

  function connect() {
    if (finished) return;
    const current = open(`${url}?after=${last}`);
    source = current;
    current.addEventListener("open", () => {
      if (source === current) onStatus("live");
    });
    current.addEventListener("forkcast", (message) => {
      if (source !== current) return;
      const event = parse(message.data);
      if (!event || event.seq <= last) return;
      if (event.seq > last + 1) return reopen();
      failures = 0;
      last = event.seq;
      onEvents([event]);
    });
    current.addEventListener("end", () => {
      if (source === current) finish("ended");
    });
    current.addEventListener("error", () => {
      if (source !== current) return;
      if (current.readyState === CLOSED) reopen();
      else onStatus("reconnecting");
    });
  }

  onStatus("connecting");
  connect();
  return () => {
    if (!finished) finish("stopped");
  };
}

export function mergeEvents(known: ForkcastEvent[], incoming: ForkcastEvent[]): ForkcastEvent[] {
  const last = known.at(-1)?.seq ?? 0;
  if (incoming.every((e, i) => e.seq === last + i + 1)) return [...known, ...incoming];
  const bySeq = new Map(known.map((e) => [e.seq, e]));
  for (const event of incoming) bySeq.set(event.seq, event);
  return [...bySeq.values()].sort((a, b) => a.seq - b.seq);
}
