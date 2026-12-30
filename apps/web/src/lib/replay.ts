import type { DemoReport, ForkcastEvent } from "@/api/types";
import { headlineCase } from "./outcomes";

export const chapters = {
  bug: "Bug",
  plan: "Plan",
  saved: "Snapshot",
  forks: "Forks",
  patches: "Patches",
  planned: "Tests",
  search: "Search",
  heldout: "Held out",
  decision: "Decision",
} as const;

export type Chapter = keyof typeof chapters;

export interface Scene {
  id: string;
  chapter: Chapter;
  kind:
    | "bug"
    | "plan"
    | "saved"
    | "forks"
    | "writing"
    | "patch"
    | "planned"
    | "search"
    | "broke"
    | "heldout"
    | "decision";
  candidateId?: string;
  caseId?: string;
  trial?: number;
}

/** One recorded event, what to show while it is the latest one, and for how long. */
export interface Frame {
  event: ForkcastEvent;
  scene: Scene;
  hold: number;
}

const text = (value: unknown) => (typeof value === "string" ? value : undefined);
const share = (total: number, n: number, least: number, most: number) =>
  Math.min(most, Math.max(least, total / Math.max(1, n)));

/**
 * Turns the event list into frames. It never adds an event or moves one: only the waiting time
 * between two events is changed, so that long gaps shrink and important moments last.
 */
export function framesOf(report: DemoReport): Frame[] {
  const { events, comparison } = report;
  const headline = headlineCase(comparison.cases, comparison.results);
  const count = (test: (e: ForkcastEvent) => boolean) => events.filter(test).length;
  const isCase = (e: ForkcastEvent) => e.type === "evaluation.case.completed";
  const originOf = (e: ForkcastEvent) =>
    text(e.data?.origin) ??
    comparison.cases.find((c) => c.case_id === e.data?.case_id)?.origin ??
    "fixed";
  const quick = {
    fixed: share(5000, count((e) => isCase(e) && originOf(e) === "fixed"), 40, 260),
    search: share(4200, count((e) => isCase(e) && ["memory", "generated"].includes(originOf(e))), 50, 260),
    heldout: share(3600, count((e) => isCase(e) && originOf(e) === "heldout"), 50, 260),
    log: share(2600, count((e) => e.type === "worker.log"), 15, 200),
  };

  const frames: Frame[] = [];
  let scene: Scene = { id: "bug", chapter: "bug", kind: "bug" };
  const failed = new Set<string>();
  const shown = new Set<string>();
  const show = (next: Scene) => {
    scene = scene.id === next.id ? scene : next;
  };

  for (const event of events) {
    const candidate = event.candidate_id ?? undefined;
    let hold = 0;
    switch (event.type) {
      case "experiment.created":
        hold = 4200;
        break;
      case "plan.ready":
        show({ id: "plan", chapter: "plan", kind: "plan" });
        hold = 4000;
        break;
      case "plan.approved":
        show({ id: "plan", chapter: "plan", kind: "plan" });
        hold = 1600;
        break;
      case "template.ready":
        show({ id: "saved", chapter: "saved", kind: "saved" });
        hold = 900;
        break;
      case "checkpoint.created":
        show({ id: "saved", chapter: "saved", kind: "saved" });
        hold = 3400;
        break;
      case "sprite.forked":
        // With few computers allowed at once, later fixes are forked after earlier ones are written.
        if (event.data?.role === "candidate") {
          if (!shown.has("writing")) show({ id: "forks", chapter: "forks", kind: "forks" });
          hold = shown.has("forks") ? 900 : 1800;
          shown.add("forks");
        }
        break;
      case "worker.started":
        if (!shown.has("writing")) show({ id: "writing", chapter: "patches", kind: "writing" });
        hold = shown.has("writing") ? 500 : 2600;
        shown.add("writing");
        break;
      case "worker.log":
        if (scene.kind === "writing") hold = quick.log;
        break;
      case "patch.ready":
      case "patch.rejected":
        show({ id: `patch-${candidate}`, chapter: "patches", kind: "patch", candidateId: candidate });
        hold = 4600;
        break;
      case "evaluation.case.completed": {
        const origin = originOf(event);
        if (origin === "fixed") {
          show({
            id: "planned",
            chapter: "planned",
            kind: "planned",
            caseId: headline?.caseId,
            trial: headline?.trial,
          });
          hold = quick.fixed;
          if (event.data?.case_id === headline?.caseId && event.data?.trial === headline?.trial)
            hold = candidate === "control" ? 3200 : 1100;
        } else if (origin === "heldout") {
          show({ id: "heldout", chapter: "heldout", kind: "heldout" });
          hold = shown.has("heldout") ? quick.heldout : 2200;
          shown.add("heldout");
        } else {
          show({ id: "search", chapter: "search", kind: "search" });
          hold = quick.search;
        }
        if (candidate && candidate !== "control" && event.data?.verdict === "fail" && !failed.has(candidate)) {
          failed.add(candidate);
          hold = Math.max(hold, 1000);
        }
        break;
      }
      case "counterexample.proposed":
        show({ id: "search", chapter: "search", kind: "search" });
        hold = shown.has("search") ? 350 : 2800;
        shown.add("search");
        break;
      case "counterexample.discovered": {
        const named = Array.isArray(event.data?.candidate_ids) ? event.data.candidate_ids : [];
        const broken = [candidate, ...named].map(text).filter((x) => x !== undefined);
        const next = broken.find((id) => !shown.has(`broke-${id}`));
        if (!next) break;
        for (const id of broken) shown.add(`broke-${id}`);
        show({
          id: `broke-${next}`,
          chapter: "search",
          kind: "broke",
          candidateId: next,
          caseId: text(event.data?.case_id),
        });
        hold = 7000;
        break;
      }
      case "decision.ready":
        show({ id: "decision", chapter: "decision", kind: "decision" });
        hold = 1500;
        break;
    }
    frames.push({ event, scene, hold });
  }
  return frames;
}

/** The last frame of each scene, where everything the scene has to show is there. */
export function stopsOf(frames: Frame[]): number[] {
  return frames.flatMap((f, i) => (frames[i + 1]?.scene.id === f.scene.id ? [] : [i]));
}

/** The clock starts when the approved work starts, not while the plan waited for a person. */
export function startOf(events: ForkcastEvent[]): number | null {
  const first =
    events.find((e) => e.type === "experiment.state" && e.data?.state === "preparing") ??
    events.find((e) => e.type === "plan.approved");
  return first?.at ? Date.parse(first.at) : null;
}

export function secondsInto(events: ForkcastEvent[], event: ForkcastEvent): number | null {
  const start = startOf(events);
  if (start === null || !event.at) return null;
  const seconds = (Date.parse(event.at) - start) / 1000;
  return seconds < 0 ? null : seconds;
}

/** From the start of the approved work to the last event, as the clock of the server saw it. */
export function runSeconds(events: ForkcastEvent[]): number | null {
  const last = events.at(-1);
  return last ? secondsInto(events, last) : null;
}
