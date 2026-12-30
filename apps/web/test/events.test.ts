import { describe, expect, it } from "vitest";
import { followEvents, mergeEvents, type StreamSource, type StreamStatus } from "@/api/events";
import type { ForkcastEvent } from "@/api/types";

const event = (seq: number) =>
  ({ seq, experiment_id: "exp_1", type: "worker.log", message: `m${seq}`, mode: "fake" }) as ForkcastEvent;

class FakeSource implements StreamSource {
  readyState = 0;
  closed = false;
  private listeners = new Map<string, (event: MessageEvent<string>) => void>();
  constructor(readonly url: string) {}
  addEventListener(type: string, listener: (event: MessageEvent<string>) => void) {
    this.listeners.set(type, listener);
  }
  close() {
    this.closed = true;
    this.readyState = 2;
  }
  fire(type: string, data = "") {
    this.listeners.get(type)?.({ data } as MessageEvent<string>);
  }
  send(seq: number) {
    this.fire("forkcast", JSON.stringify(event(seq)));
  }
}

function setup(after = 0) {
  const sources: FakeSource[] = [];
  const seen: number[] = [];
  const statuses: StreamStatus[] = [];
  const waits: { run: () => void; ms: number; cancelled: boolean }[] = [];
  const stop = followEvents({
    url: "/events",
    after,
    open: (url) => {
      const source = new FakeSource(url);
      sources.push(source);
      return source;
    },
    onEvents: (events) => seen.push(...events.map((e) => e.seq)),
    onStatus: (status) => statuses.push(status),
    schedule: (run, ms) => {
      const wait = { run, ms, cancelled: false };
      waits.push(wait);
      return () => {
        wait.cancelled = true;
      };
    },
  });
  const source = (i: number) => {
    const found = sources[i];
    if (!found) throw new Error(`no source ${i}`);
    return found;
  };
  return { sources, source, seen, statuses, waits, stop };
}

describe("followEvents", () => {
  it("starts after the last known event and drops repeats", () => {
    const s = setup(4);
    expect(s.source(0).url).toBe("/events?after=4");
    s.source(0).fire("open");
    for (const seq of [4, 5, 5, 6, 3]) s.source(0).send(seq);
    expect(s.seen).toEqual([5, 6]);
    expect(s.statuses).toEqual(["connecting", "live"]);
  });

  it("lets the browser retry a dropped connection by itself", () => {
    const s = setup();
    s.source(0).send(1);
    s.source(0).readyState = 0;
    s.source(0).fire("error");
    expect(s.statuses.at(-1)).toBe("reconnecting");
    expect(s.sources).toHaveLength(1);
    s.source(0).fire("open");
    expect(s.statuses.at(-1)).toBe("live");
  });

  it("reopens from the last event when the browser gave up, and waits longer each time", () => {
    const s = setup();
    s.source(0).send(1);
    s.source(0).send(2);
    for (const i of [0, 1, 2]) {
      s.source(i).readyState = 2;
      s.source(i).fire("error");
      s.waits.at(-1)?.run();
    }
    expect(s.source(3).url).toBe("/events?after=2");
    expect(s.waits.map((w) => w.ms)).toEqual([1000, 2000, 4000]);
    s.source(3).send(3);
    s.source(3).readyState = 2;
    s.source(3).fire("error");
    expect(s.waits.at(-1)?.ms).toBe(1000);
  });

  it("asks again when an event is missing", () => {
    const s = setup();
    s.source(0).send(1);
    s.source(0).send(3);
    expect(s.seen).toEqual([1]);
    expect(s.source(0).closed).toBe(true);
    s.waits[0]?.run();
    expect(s.source(1).url).toBe("/events?after=1");
    s.source(0).send(2);
    s.source(1).send(2);
    s.source(1).send(3);
    expect(s.seen).toEqual([1, 2, 3]);
  });

  it("closes on end and never reopens", () => {
    const s = setup();
    s.source(0).fire("end", "{}");
    expect(s.statuses.at(-1)).toBe("ended");
    expect(s.source(0).closed).toBe(true);
    s.stop();
    expect(s.statuses.at(-1)).toBe("ended");
    expect(s.waits).toHaveLength(0);
  });

  it("cancels a pending retry when the page goes away", () => {
    const s = setup();
    s.source(0).readyState = 2;
    s.source(0).fire("error");
    s.stop();
    expect(s.waits[0]?.cancelled).toBe(true);
    s.waits[0]?.run();
    expect(s.sources).toHaveLength(1);
  });

  it("ignores a message that is not an event", () => {
    const s = setup();
    s.source(0).fire("forkcast", "not json");
    s.source(0).fire("forkcast", "null");
    s.source(0).fire("forkcast", '{"seq":"1"}');
    expect(s.seen).toEqual([]);
  });
});

it("merges events without repeats and in order", () => {
  const merged = mergeEvents([event(1), event(2)], [event(2), event(4), event(3)]);
  expect(merged.map((e) => e.seq)).toEqual([1, 2, 3, 4]);
});
