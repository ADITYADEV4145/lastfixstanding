"use client";

import { useMemo, useState } from "react";
import type { CandidateState, ComparisonView, ExperimentView, LastFixEvent } from "@/api/types";
import { useMedia } from "@/hooks/use-media";
import { sideBySide } from "@/lib/facts";
import { formatMoment, formatSeconds, formatSpan, joinWords, plural } from "@/lib/format";
import { isRehearsal } from "@/lib/provenance";
import { type Column, type LaneRun, runOf, tallyOf } from "@/lib/run";
import { caseName, modeWords, timelineStateWords } from "@/lib/words";
import { LaneTag, VerdictGlyph } from "../glyphs";
import { ROOM_FOR_DRAWING } from "../lines/board";
import { Legend } from "../lines/legend";
import type { TestLink } from "../lines/parts";
import { Upright } from "../lines/upright";
import { Wide } from "../lines/wide";
import { Code, Facts, Nothing } from "../states";

interface Node {
  id: string;
  title: string;
  note: string;
  state: string;
  verdict: "pass" | "fail" | "infra_error" | null;
  lane: LaneRun | null;
}

/** The fork where a patch is tested is not a proposal, so it passes or fails and is never "rejected". */
function stateWords(state: CandidateState | null | undefined, testing: boolean): string {
  if (testing && state === "qualified") return "Passed every test";
  if (testing && state === "rejected") return "Failed a test";
  return state ? timelineStateWords[state] : "Not reported";
}
const verdictOf = (state: CandidateState | null | undefined): Node["verdict"] =>
  state === "qualified" ? "pass" : state === "rejected" ? "fail" : state === "error" ? "infra_error" : null;

function nodesOf(view: ExperimentView, lanes: LaneRun[]): Node[] {
  const words = modeWords[view.spec.mode];
  const checkpoint = view.checkpoint?.checkpoint_id ?? view.spec.checkpoint_id;
  return [
    {
      id: "saved",
      title: `The ${words.saved}`,
      note: checkpoint ?? "",
      state: checkpoint ? "Saved" : "Not saved yet",
      verdict: null,
      lane: null,
    },
    ...lanes.flatMap((lane): Node[] => {
      const { worker, evaluations, id, title } = lane.lane;
      const control = id === "control";
      const tester = control ? worker : evaluations.at(-1);
      const list: Node[] = [];
      if (lane.written || (worker && !control))
        list.push({
          id: `write:${id}`,
          title,
          note: lane.written ?? "",
          state: stateWords(worker?.state, false),
          verdict: verdictOf(worker?.state),
          lane,
        });
      if (lane.forks.length > 0 || control)
        list.push({
          id: `test:${id}`,
          title: control ? title : `Clean ${lane.forks.length === 1 ? words.one : words.many} for the patch`,
          note: joinWords(lane.forks.map((f) => f.name)),
          state: stateWords(tester?.state, true),
          verdict: control && tester?.state !== "error" ? null : verdictOf(tester?.state),
          lane,
        });
      return list;
    }),
  ];
}

function Details({
  node,
  view,
  columns,
}: {
  node: Node;
  view: ExperimentView;
  columns: Column[];
}) {
  const { lane } = node;
  const testing = node.id.startsWith("test:") || lane?.lane.id === "control";
  const words = modeWords[view.spec.mode];
  const rows: [string, React.ReactNode][] = [];
  const ids: [string, React.ReactNode][] = [];
  let about: string;
  let error: string | null | undefined = null;
  if (!lane) {
    about = "The shop, its packages and its data, saved once. Every timeline is a fork of this and none of them can change it.";
    rows.push(["Where", words.place], ["Saved", view.checkpoint ? formatMoment(view.checkpoint.created_at) : "Time not recorded"]);
    ids.push(
      ["Checkpoint", <Code key="k">{view.checkpoint?.checkpoint_id ?? view.spec.checkpoint_id ?? "Not saved yet"}</Code>],
      ["Name", <Code key="s">{view.template?.name ?? view.checkpoint?.source_sandbox ?? "Not reported"}</Code>],
      ["Commit", <Code key="c">{view.spec.base_commit}</Code>],
      ["Starting data", <Code key="f">{view.spec.fixture_digest}</Code>],
    );
  } else {
    const { worker, evaluations, patch, hypothesis, id } = lane.lane;
    const timeline = testing ? (id === "control" ? worker : evaluations.at(-1)) : worker;
    const run = (view.agent_runs ?? []).find((r) => r.agent_run_id === timeline?.agent_run_id);
    error = timeline?.error;
    about = !testing
      ? (hypothesis?.approach ?? "")
      : id === "control"
        ? "A fresh fork of the checkpoint, tested as it is, to measure the bug itself."
        : view.spec.mode === "sprites"
          ? "A fresh fork of the checkpoint with only the patch applied. Whatever wrote the patch never had access to it."
          : "A fresh fork of the checkpoint with only the patch applied, and nothing else from the fork it was written in.";
    rows.push(["State", node.state], ["Where", words.place]);
    if (timeline?.started_at) rows.push(["Started", formatMoment(timeline.started_at)]);
    if (timeline?.ended_at) rows.push(["Until the decision", formatSpan(timeline.started_at, timeline.ended_at)]);
    if (run && !testing)
      rows.push([
        "Coding agent",
        run.adapter === "fake"
          ? "None, a prepared patch was applied"
          : run.adapter === "replay"
            ? "None, the champion's patch from an earlier run was applied"
            : `${run.adapter}, ${run.model ?? "model not reported"}, ${formatSeconds(run.duration_seconds)}${run.timed_out ? ", ran out of time" : ""}`,
      ]);
    if (patch && !testing)
      rows.push(["Patch", `${patch.lines_added} added, ${patch.lines_removed} removed in ${joinWords(patch.changed_paths)}`]);
    if (testing) {
      const { ran, passed } = tallyOf(lane.marks);
      if (ran) rows.push(["Tests", `${passed} of ${ran} passed`]);
      if (lane.stop) {
        const column = columns[lane.stop.index];
        rows.push(["Stopped at", column ? `Test ${column.number}, ${caseName(column.workload)}` : "Not known"]);
      }
    }
    if (run?.notes && !testing) rows.push(["Note", <span key="n" className="whitespace-pre-wrap">{run.notes}</span>]);
    const forks = testing ? lane.forks.map((f) => f.name) : lane.written ? [lane.written] : [];
    ids.push(
      [forks.length > 1 ? "Forks, in order" : "Fork", forks.length ? <span key="s" className="block space-y-1">{forks.map((f) => <span key={f} className="block"><Code>{f}</Code></span>)}</span> : "None yet"],
      ["Last sandbox ID", timeline?.sandbox_id ? <Code key="i">{timeline.sandbox_id}</Code> : "None yet"],
      ["Forked from", timeline?.checkpoint_id ? <Code key="k">{timeline.checkpoint_id}</Code> : "Not recorded"],
      ["Timeline ID", <Code key="t">{timeline?.timeline_id ?? "Not reported"}</Code>],
    );
  }
  return (
    <div>
      <h3 className="flex items-center gap-3 text-lead font-bold">
        {lane && <LaneTag tag={lane.lane.tag} tone={lane.lane.tone} />}
        {lane && testing && lane.lane.id !== "control" ? `${node.title}: ${lane.lane.title}` : node.title}
      </h3>
      <p className="mt-2 max-w-[68ch] text-dim">{about}</p>
      {error && (
        <p className="mt-3 flex max-w-[80ch] items-start gap-2">
          <span className="mt-1">
            <VerdictGlyph verdict={node.verdict === "fail" ? "fail" : "infra_error"} />
          </span>
          <span className="min-w-0 [overflow-wrap:anywhere]">{error}</span>
        </p>
      )}
      <div className="mt-4 grid grid-cols-1 items-start gap-x-14 gap-y-6 lg:grid-cols-2">
        <Facts rows={rows} />
        <section aria-label="Identifiers">
          <Facts rows={ids} />
        </section>
      </div>
    </div>
  );
}

const Dot = ({ active }: { active: boolean }) => (
  <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true" className={`shrink-0 ${active ? "working" : ""}`}>
    <circle cx="8" cy="8" r="5" fill={active ? "var(--color-paper)" : "none"} stroke="var(--color-edge)" strokeWidth="1.5" />
  </svg>
);

export function Multiverse({
  view,
  comparison,
  events,
  href,
}: {
  view: ExperimentView;
  comparison: ComparisonView | null;
  events: LastFixEvent[];
  href: TestLink;
}) {
  const wide = useMedia(ROOM_FOR_DRAWING);
  const [layout, setLayout] = useState<"map" | "list">("map");
  const [chosen, setChosen] = useState("");
  const run = useMemo(() => runOf(view, comparison, events), [view, comparison, events]);
  const nodes = nodesOf(view, run.lanes);
  const node = nodes.find((n) => n.id === chosen || (chosen === "write:control" && n.id === "test:control"));
  const words = modeWords[view.spec.mode];
  const forks = run.lanes.reduce((n, l) => n + l.forks.length + (l.written ? 1 : 0), 0);
  const together = sideBySide(view, events);
  const picking = { chosen, onPick: (id: string) => setChosen(id === chosen ? "" : id) };
  return (
    <section aria-labelledby="multiverse">
      <div className="mb-8 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 id="multiverse" className="figure text-head-m">
            {forks === 0 ? `One ${words.saved}, not forked yet` : `One ${words.saved}, ${plural(forks, "fork")}`}
          </h2>
          <p className="mt-1 max-w-[76ch] text-dim">
            A fix is never tested in the fork it was written in. Only its patch goes on, to a clean
            fork of the same checkpoint.
            {together && !isRehearsal(view) && view.spec.hypotheses.length > 1 && ` The fixes were written ${together.peak > 1 ? "side by side, " : ""}${together.words}.`}
          </p>
        </div>
        <div role="group" aria-label="Layout" className="flex">
          {(["map", "list"] as const).map((name) => (
            <button
              key={name}
              type="button"
              aria-pressed={layout === name}
              onClick={() => setLayout(name)}
              className="button rounded-none first:rounded-l-[0.7rem] last:rounded-r-[0.7rem] not-first:border-l-0 aria-pressed:bg-paper aria-pressed:font-bold aria-pressed:text-ink"
            >
              {name === "map" ? "Map" : "List"}
            </button>
          ))}
        </div>
      </div>
      {!run.saved && forks === 0 && (
        <Nothing title="Nothing has been saved or forked yet">
          <p>Each fork is drawn here when the server reports that it exists.</p>
        </Nothing>
      )}
      {layout === "map" && (run.saved || forks > 0) && (
        <>
          {wide ? (
            <Wide run={run} view={view} href={href} picking={picking} />
          ) : (
            <Upright run={run} view={view} href={href} picking={picking} />
          )}
          <div className="mt-6 space-y-2">
            <Legend run={run} upright={!wide} />
            <p className="text-note text-dim">
              {wide ? "Left to right" : "Top to bottom"} is the order of the work, not a time scale. Choose a
              fork for its details, or a test to see what happened in it.
            </p>
          </div>
          <div aria-live="polite">
            {node && (
              <div className="mt-8 border-t border-edge pt-6">
                <Details node={node} view={view} columns={run.columns} />
              </div>
            )}
          </div>
        </>
      )}
      {layout === "list" && (
        <ol className="border-b border-rule">
          {nodes.map((item) => {
            const open = item.id === chosen;
            const inner = item.lane && item.id.startsWith("test:") && item.lane.lane.id !== "control";
            return (
              <li key={item.id} className={`border-t border-rule ${inner ? "ml-10" : ""}`}>
                <button
                  type="button"
                  aria-expanded={open}
                  onClick={() => picking.onPick(item.id)}
                  className={`flex min-h-14 w-full items-center gap-3 py-2 text-left ${open ? "bg-raise" : "hover:bg-panel"}`}
                >
                  {item.lane && <LaneTag tag={item.lane.lane.tag} tone={item.lane.lane.tone} size="sm" />}
                  <span className="min-w-0 flex-1">
                    <span className="block leading-5 font-bold">{item.title}</span>
                    <span className="block font-mono text-note break-words text-dim">{item.note}</span>
                  </span>
                  <span className="flex max-w-[40%] items-center gap-2 text-note">
                    {item.verdict ? (
                      <VerdictGlyph verdict={item.verdict} />
                    ) : (
                      <Dot active={["Forking", "Writing the fix", "Being tested"].includes(item.state)} />
                    )}
                    {item.state}
                  </span>
                </button>
                {open && (
                  <div className="pt-4 pb-6">
                    <Details node={item} view={view} columns={run.columns} />
                  </div>
                )}
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}
