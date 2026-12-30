import type { CandidateState, ExperimentView, Timeline } from "@/api/types";
import { type Lane, type LaneTone, lanesOf } from "./lanes";
import { modeWords, timelineStateWords } from "./words";

export const NODE_WIDTH = 240;
export const NODE_HEIGHT = 108;
const COLUMN = 340;
const ROW = 152;

export interface GraphNode {
  id: string;
  kind: "issue" | "saved" | "worker" | "evaluation";
  title: string;
  subtitle: string;
  status: string;
  state: CandidateState | null;
  lane: Lane | null;
  timeline: Timeline | null;
  x: number;
  y: number;
}

export interface GraphEdge {
  id: string;
  source: string;
  target: string;
  kind: "copy" | "fork" | "patch";
  tone: LaneTone;
  under: number | null;
  active: boolean;
}

export interface Graph {
  nodes: GraphNode[];
  edges: GraphEdge[];
  savedSandbox: string | null;
  checkpoint: string | null;
  height: number;
}

const working = new Set<CandidateState>(["provisioning", "implementing", "verifying"]);
export const isWorking = (state: CandidateState | null) => state !== null && working.has(state);

/** The fork where a patch is tested is not a proposal, so it passes or fails and is never "rejected". */
function statusOf(timeline: Timeline): string {
  const state = timeline.state ?? "queued";
  if (timeline.role === "evaluation") {
    if (state === "qualified") return "Passed every test";
    if (state === "rejected") return "Failed a test";
  }
  return timelineStateWords[state];
}

const idOf = (t: Timeline) => t.timeline_id ?? `${t.role}-${t.candidate_id}`;

/** Only timelines the server reported become nodes. A planned fix without one is not drawn. */
export function buildGraph(view: ExperimentView): Graph {
  const lanes = lanesOf(view).filter((l) => l.worker || l.evaluations.length > 0);
  const checkpoint = view.checkpoint?.checkpoint_id ?? view.spec.checkpoint_id ?? null;
  const savedSandbox = view.template?.name ?? view.checkpoint?.source_sandbox ?? null;
  const nodes: GraphNode[] = [];
  const edges: GraphEdge[] = [];

  let row = 0;
  for (const lane of lanes) {
    const height = Math.max(1, lane.evaluations.length);
    const tests = lane.evaluations.length;
    const copyName = (i: number) =>
      tests > 1 ? `Clean fork ${i + 1} of ${tests}` : "Clean fork with only the patch";
    const add = (timeline: Timeline, title: string, kind: "worker" | "evaluation", x: number, y: number) =>
      nodes.push({
        id: idOf(timeline),
        kind,
        title,
        subtitle: timeline.sandbox_name ?? "No sandbox yet",
        status: statusOf(timeline),
        state: timeline.state ?? "queued",
        lane,
        timeline,
        x: x * COLUMN,
        y: y * ROW,
      });
    if (lane.worker) {
      add(lane.worker, lane.title, "worker", 2, row + (height - 1) / 2);
      edges.push({
        id: `fork-${idOf(lane.worker)}`,
        source: "saved",
        target: idOf(lane.worker),
        kind: "fork",
        tone: lane.tone,
        under: null,
        active: isWorking(lane.worker.state ?? null),
      });
    }
    lane.evaluations.forEach((timeline, i) => {
      add(timeline, copyName(i), "evaluation", 3, row + i);
      edges.push({
        id: `fork-${idOf(timeline)}`,
        source: "saved",
        target: idOf(timeline),
        kind: "fork",
        tone: lane.tone,
        under: lane.worker ? (row + height - 1) * ROW + NODE_HEIGHT + 18 : null,
        active: isWorking(timeline.state ?? null),
      });
      if (lane.worker && lane.patch)
        edges.push({
          id: `patch-${idOf(timeline)}`,
          source: idOf(lane.worker),
          target: idOf(timeline),
          kind: "patch",
          tone: lane.tone,
          under: null,
          active: false,
        });
    });
    row += height;
  }

  const middle = (Math.max(1, row) - 1) / 2;
  const issue = view.spec.issue;
  nodes.unshift({
    id: "saved",
    kind: "saved",
    title: `The ${modeWords[view.spec.mode].saved}`,
    subtitle: checkpoint ?? "Not saved yet",
    status: checkpoint ? "Saved" : "Not ready",
    state: null,
    lane: null,
    timeline: null,
    x: COLUMN,
    y: middle * ROW,
  });
  nodes.unshift({
    id: "issue",
    kind: "issue",
    title: issue?.title ?? "The goal",
    subtitle: issue ? `${issue.repo_owner}/${issue.repo_name}` : "Typed by the owner",
    status: issue ? `Issue ${issue.number}` : "No issue attached",
    state: null,
    lane: null,
    timeline: null,
    x: 0,
    y: middle * ROW,
  });
  edges.unshift({
    id: "issue-saved",
    source: "issue",
    target: "saved",
    kind: "copy",
    tone: "base",
    under: null,
    active: false,
  });
  return { nodes, edges, savedSandbox, checkpoint, height: (Math.max(1, row) - 1) * ROW + NODE_HEIGHT + 18 };
}

export function underPath(
  sx: number,
  sy: number,
  tx: number,
  ty: number,
  under: number,
): string {
  const start = sx + (COLUMN - NODE_WIDTH);
  const end = tx - (COLUMN - NODE_WIDTH);
  const pull = (COLUMN - NODE_WIDTH) / 2;
  return [
    `M${sx} ${sy}`,
    `C${sx + pull} ${sy} ${start - pull} ${under} ${start} ${under}`,
    `L${end} ${under}`,
    `C${end + pull} ${under} ${tx - pull} ${ty} ${tx} ${ty}`,
  ].join(" ");
}
