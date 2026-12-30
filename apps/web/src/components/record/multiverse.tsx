"use client";

import {
  Background,
  BaseEdge,
  Controls,
  type Edge,
  type EdgeProps,
  getBezierPath,
  Handle,
  type Node,
  type NodeProps,
  Position,
  ReactFlow,
  type ReactFlowInstance,
} from "@xyflow/react";
import { useEffect, useMemo, useRef, useState } from "react";
import type { ComparisonView, ExperimentView } from "@/api/types";
import { useMedia } from "@/hooks/use-media";
import { formatMoment, formatSeconds, formatSpan, joinWords, plainText, plural, shortName } from "@/lib/format";
import {
  buildGraph,
  type Graph,
  type GraphEdge,
  type GraphNode,
  isWorking,
  NODE_HEIGHT,
  NODE_WIDTH,
  underPath,
} from "@/lib/graph";
import { modeWords } from "@/lib/words";
import { LaneTag, toneColor, toneDash, VerdictGlyph } from "../glyphs";
import { Code, Facts, Nothing } from "../states";
import { tally } from "./case-matrix";

type FlowNode = Node<{ item: GraphNode }, "stage">;
type FlowEdge = Edge<{ item: GraphEdge }, "link">;

const Measured = () => (
  <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true" className="shrink-0">
    <path d="M1 4.5h12v5H1zM4 4.5v2.5m3-2.5v3.5m3-3.5v2.5" fill="none" stroke="var(--color-base)" strokeWidth="1.5" />
  </svg>
);

export function StateMark({ node }: { node: GraphNode }) {
  if (node.state === "qualified") return <VerdictGlyph verdict="pass" size={14} />;
  if (node.state === "rejected") return <VerdictGlyph verdict="fail" size={14} />;
  if (node.state === "measured") return <Measured />;
  if (node.state === "error") return <VerdictGlyph verdict="infra_error" size={14} />;
  const color = node.lane ? toneColor[node.lane.tone] : "var(--color-base)";
  return (
    <svg
      width="14"
      height="14"
      viewBox="0 0 14 14"
      aria-hidden="true"
      className={`shrink-0 ${isWorking(node.state) ? "working" : ""}`}
    >
      <circle
        cx="7"
        cy="7"
        r="5"
        fill={isWorking(node.state) || node.kind === "saved" ? color : "none"}
        stroke={color}
        strokeWidth="2"
      />
    </svg>
  );
}

export function StageBody({ node, selected }: { node: GraphNode; selected: boolean }) {
  return (
    <div
      className={`flex flex-col justify-between border bg-panel px-3 py-2 text-left ${
        selected ? "border-paper" : "border-rule"
      }`}
      style={{
        width: NODE_WIDTH,
        height: NODE_HEIGHT,
        borderLeft: `4px ${node.lane?.tone === "violet" ? "dashed" : node.lane?.tone === "rose" ? "dotted" : "solid"} ${
          node.lane ? toneColor[node.lane.tone] : "var(--color-edge)"
        }`,
      }}
    >
      <div className="flex items-center gap-2">
        {node.lane && <LaneTag tag={node.lane.tag} tone={node.lane.tone} small />}
        <span className="line-clamp-2 text-sm leading-tight font-bold">{node.title}</span>
      </div>
      <span className="truncate font-mono text-xs text-dim">{shortName(node.subtitle)}</span>
      <span className="flex items-center gap-2 text-xs">
        <StateMark node={node} />
        <span className="truncate">{node.status}</span>
      </span>
    </div>
  );
}

function Stage({ data, selected }: NodeProps<FlowNode>) {
  return (
    <>
      <Handle type="target" position={Position.Left} isConnectable={false} />
      <StageBody node={data.item} selected={selected} />
      <Handle type="source" position={Position.Right} isConnectable={false} />
    </>
  );
}

function Link(props: EdgeProps<FlowEdge>) {
  const { sourceX, sourceY, targetX, targetY, data } = props;
  const item = data?.item;
  const [bezier] = getBezierPath(props);
  const path =
    item && item.under !== null
      ? underPath(sourceX, sourceY, targetX, targetY, item.under)
      : bezier;
  const patch = item?.kind === "patch";
  return (
    <BaseEdge
      path={path}
      className={item?.active ? "working" : ""}
      style={{
        stroke: patch ? "var(--color-paper)" : toneColor[item?.tone ?? "base"],
        strokeWidth: patch ? 1.5 : 2.5,
        strokeDasharray: patch ? "1 5" : toneDash[item?.tone ?? "base"],
        strokeLinecap: patch ? "round" : "butt",
      }}
    />
  );
}

const fit = { padding: { x: "28px", y: "24px" }, maxZoom: 1.1 } as const;
const nodeTypes = { stage: Stage };
const edgeTypes = { link: Link };

export function toFlow(graph: Graph, selected: string) {
  const nodes: FlowNode[] = graph.nodes.map((item) => ({
    id: item.id,
    type: "stage",
    position: { x: item.x, y: item.y },
    width: NODE_WIDTH,
    height: NODE_HEIGHT,
    handles: [
      { type: "target", position: Position.Left, x: 0, y: NODE_HEIGHT / 2, width: 1, height: 1 },
      {
        type: "source",
        position: Position.Right,
        x: NODE_WIDTH,
        y: NODE_HEIGHT / 2,
        width: 1,
        height: 1,
      },
    ],
    data: { item },
    selected: item.id === selected,
    ariaLabel: `${item.lane ? `Timeline ${item.lane.tag}. ` : ""}${item.title}. ${item.subtitle}. ${item.status}.`,
  }));
  const edges: FlowEdge[] = graph.edges.map((item) => ({
    id: item.id,
    type: "link",
    source: item.source,
    target: item.target,
    data: { item },
    focusable: false,
  }));
  return { nodes, edges };
}

function Inspector({
  node,
  graph,
  view,
  comparison,
}: {
  node: GraphNode;
  graph: Graph;
  view: ExperimentView;
  comparison: ComparisonView | null;
}) {
  const { timeline, lane } = node;
  const rows: [string, React.ReactNode][] = [];
  if (node.kind === "issue") {
    const { issue } = view.spec;
    if (issue) {
      rows.push(["Repository", <Code key="r">{`${issue.repo_owner}/${issue.repo_name}`}</Code>]);
      rows.push([
        "Read through",
        issue.source === "sprites_connector"
          ? "The Sprites GitHub connector"
          : "A local file, not GitHub",
      ]);
    }
    rows.push(["Commit", <Code key="c">{view.spec.base_commit}</Code>]);
  } else if (node.kind === "saved") {
    rows.push(
      ["Checkpoint", graph.checkpoint ? <Code key="k">{graph.checkpoint}</Code> : "Not saved yet"],
      [
        "Sandbox",
        graph.savedSandbox ? <Code key="s">{graph.savedSandbox}</Code> : "Name not reported",
      ],
      ["Commit", <Code key="c">{view.spec.base_commit}</Code>],
      ["Starting data", <Code key="f">{view.spec.fixture_digest}</Code>],
      ["Where", modeWords[view.spec.mode].place],
    );
  } else if (timeline && lane) {
    const run = (view.agent_runs ?? []).find((r) => r.agent_run_id === timeline.agent_run_id);
    const tested = tally(
      (comparison?.results ?? []).filter((r) => r.timeline_id === timeline.timeline_id),
    );
    rows.push(
      ["State", node.status],
      ["Sandbox", timeline.sandbox_name ? <Code key="s">{timeline.sandbox_name}</Code> : "None yet"],
      ["Sandbox ID", timeline.sandbox_id ? <Code key="i">{timeline.sandbox_id}</Code> : "None yet"],
      ["Forked from", timeline.checkpoint_id ? <Code key="k">{timeline.checkpoint_id}</Code> : "Not recorded"],
      ["Timeline ID", <Code key="t">{timeline.timeline_id}</Code>],
      ["Started", timeline.started_at ? formatMoment(timeline.started_at) : "Not started"],
      ["Took", timeline.ended_at ? formatSpan(timeline.started_at, timeline.ended_at) : "Not finished"],
      ["Where", modeWords[timeline.mode].place],
    );
    if (run)
      rows.push([
        "Coding agent",
        `${run.adapter}${run.model ? `, ${run.model}` : ", model not reported"}, ${formatSeconds(run.duration_seconds)}${run.timed_out ? ", ran out of time" : ""}`,
      ]);
    if (lane.patch && node.kind === "worker")
      rows.push([
        "Patch",
        `${lane.patch.lines_added} added, ${lane.patch.lines_removed} removed in ${joinWords(lane.patch.changed_paths)}`,
      ]);
    if (tested.ran) rows.push(["Trials", `${tested.passed} of ${plural(tested.ran, "trial")} passed`]);
    if (run?.notes) rows.push(["Agent's note", <span key="n" className="whitespace-pre-wrap">{run.notes}</span>]);
  }
  return (
    <div>
      <h3 className="flex items-center gap-3 text-lg leading-snug font-bold">
        {lane && <LaneTag tag={lane.tag} tone={lane.tone} />}
        {node.title}
      </h3>
      {timeline?.error && (
        <p className="mt-3 border-l-4 border-hold bg-panel px-4 py-2">{timeline.error}</p>
      )}
      <p className="mt-2 mb-4 max-w-[68ch] text-dim">
        {node.kind === "issue" && plainText(view.spec.issue?.body || view.spec.goal)}
        {node.kind === "saved" &&
          "The shop, its packages and its data, saved once. Every timeline is a fork of this and none of them can change it."}
        {node.kind === "worker" &&
          (lane?.hypothesis?.approach ?? "The shop with no change, to measure the bug itself.")}
        {node.kind === "evaluation" &&
          (lane?.id === "control"
            ? "A fresh fork of the checkpoint, tested as it is."
            : "A fresh fork of the checkpoint with only the patch applied. Whatever wrote the patch never had access to it.")}
      </p>
      <Facts rows={rows} />
    </div>
  );
}

export function Multiverse({
  view,
  comparison,
}: {
  view: ExperimentView;
  comparison: ComparisonView | null;
}) {
  const wide = useMedia("(min-width: 64rem)");
  const [asked, setAsked] = useState<"map" | "list" | null>(null);
  const [selected, setSelected] = useState("saved");
  const [canvas, setCanvas] = useState<ReactFlowInstance<FlowNode, FlowEdge> | null>(null);
  const graph = useMemo(() => buildGraph(view), [view]);
  const flow = useMemo(() => toFlow(graph, selected), [graph, selected]);
  const layout = wide ? (asked ?? "map") : "list";
  const node =
    graph.nodes.find((n) => n.id === selected) ??
    (layout === "map" ? graph.nodes.find((n) => n.kind === "saved") : undefined);
  const inspector = node && (
    <Inspector node={node} graph={graph} view={view} comparison={comparison} />
  );
  const count = graph.nodes.length;
  const frame = useRef<HTMLDivElement>(null);
  useEffect(() => {
    // Forks keep arriving while an experiment runs, so the view has to make room for them. The
    // layout is known here, which spares waiting for the new boxes to be measured.
    const box = frame.current?.getBoundingClientRect();
    if (!canvas || !box) return;
    const width = Math.max(...graph.nodes.map((n) => n.x)) + NODE_WIDTH;
    const zoom = Math.min(1.1, (box.width - 56) / width, (box.height - 48) / graph.height);
    void canvas.setViewport({
      x: (box.width - width * zoom) / 2,
      y: (box.height - graph.height * zoom) / 2,
      zoom,
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- a change of state must not undo a zoom
  }, [canvas, count, graph.height, layout]);
  const words = modeWords[view.spec.mode];
  const forks = graph.nodes.filter((n) => n.timeline).length;

  return (
    <section aria-labelledby="multiverse">
      <div className="mb-5 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 id="multiverse" className="figure text-[1.75rem]">
            {forks === 0
              ? `One ${words.saved}, not forked yet`
              : `One ${words.saved}, ${plural(forks, "fork")}`}
          </h2>
          <p className="mt-2 max-w-[68ch] text-dim">
            A fix is never tested in the fork it was written in. Only its patch, the dotted line,
            goes on to a clean fork of the same checkpoint.
          </p>
        </div>
        {wide && (
          <div role="group" aria-label="Layout" className="flex">
            {(["map", "list"] as const).map((name) => (
              <button
                key={name}
                type="button"
                aria-pressed={layout === name}
                onClick={() => setAsked(name)}
                className="button not-first:border-l-0 aria-pressed:bg-paper aria-pressed:font-bold aria-pressed:text-ink"
              >
                {name === "map" ? "Map" : "List"}
              </button>
            ))}
          </div>
        )}
      </div>
      {forks === 0 && (
        <div className="mb-6">
          <Nothing title="No forks yet">
            <p>Each fork appears here when the server reports that it exists.</p>
          </Nothing>
        </div>
      )}
      {layout === "map" ? (
        <div className="space-y-8">
          <div
            ref={frame}
            className="border border-rule"
            style={{ height: Math.min(1040, Math.max(340, graph.height * 1.1 + 70)) }}
          >
            <ReactFlow
              nodes={flow.nodes}
              edges={flow.edges}
              nodeTypes={nodeTypes}
              edgeTypes={edgeTypes}
              onNodesChange={(changes) => {
                for (const change of changes)
                  if (change.type === "select" && change.selected) setSelected(change.id);
              }}
              onNodeClick={(_, clicked) => setSelected(clicked.id)}
              onInit={setCanvas}
              fitViewOptions={fit}
              minZoom={0.4}
              maxZoom={1.6}
              nodesDraggable={false}
              nodesConnectable={false}
              deleteKeyCode={null}
              preventScrolling={false}
              zoomOnScroll={false}
              className="dark"
            >
              <Background gap={24} color="var(--color-rule)" />
              <Controls showInteractive={false} />
            </ReactFlow>
          </div>
          <div aria-live="polite">{inspector}</div>
        </div>
      ) : (
        <ol className="border-b border-rule">
          {graph.nodes.map((item) => {
            const open = item.id === node?.id;
            return (
              <li
                key={item.id}
                className={`border-t border-rule ${
                  item.kind === "evaluation" ? "ml-10" : item.kind === "worker" ? "ml-5" : ""
                }`}
              >
                <button
                  type="button"
                  aria-expanded={open}
                  onClick={() => setSelected(open ? "" : item.id)}
                  className={`flex min-h-14 w-full items-center gap-3 px-2 py-2 text-left ${open ? "bg-raise" : "hover:bg-panel"}`}
                >
                  {item.lane && <LaneTag tag={item.lane.tag} tone={item.lane.tone} small />}
                  <span className="min-w-0 flex-1">
                    <span className="block leading-snug font-bold">{item.title}</span>
                    <span className="block font-mono text-xs break-all text-dim">
                      {item.subtitle}
                    </span>
                  </span>
                  <span className="flex max-w-[40%] items-center gap-2 text-sm">
                    <StateMark node={item} />
                    {item.status}
                  </span>
                </button>
                {open && <div className="px-2 pt-3 pb-6">{inspector}</div>}
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}
