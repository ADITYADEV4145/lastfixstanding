"use client";

import { useState } from "react";
import type { ComparisonView, ConnectorEvidence, ExperimentView, ForkcastEvent } from "@/api/types";
import { sideBySide, untouched } from "@/lib/facts";
import { formatClock, formatMoment } from "@/lib/format";
import type { Lane } from "@/lib/lanes";
import { eventWords, foldLog, foldWords } from "@/lib/log";
import { capabilityWords, modeWords } from "@/lib/words";
import { LaneTag, VerdictGlyph } from "../glyphs";
import { Matches } from "../matches";
import { Code, Facts, Heading, Nothing } from "../states";

const agentOutput = (e: ForkcastEvent) => e.type === "worker.log";
const columns = "grid grid-cols-[2.25rem_4.25rem_minmax(0,1fr)] gap-x-2 md:grid-cols-[2.75rem_4.75rem_minmax(0,1fr)_auto]";
const line = `${columns} min-h-9 items-start px-3 py-2 text-note`;

function Row({
  event,
  view,
  comparison,
  lanes,
}: {
  event: ForkcastEvent;
  view: ExperimentView;
  comparison: ComparisonView | null;
  lanes: Lane[];
}) {
  const lane = lanes.find((l) => l.id === event.candidate_id);
  const quiet = agentOutput(event);
  const failed = event.type === "evaluation.case.completed" && event.data?.verdict !== "pass";
  const cells = (
    <>
      <span data-seq={event.seq} className="text-dim tabular-nums">
        {event.seq}
      </span>
      <span className="text-dim tabular-nums">{formatClock(event.at)}</span>
      <span className="flex min-w-0 items-start gap-2">
        {lane && <LaneTag tag={lane.tag} tone={lane.tone} size="xs" />}
        <span className={`min-w-0 [overflow-wrap:anywhere] ${quiet ? "font-mono whitespace-pre-wrap" : ""} ${failed ? "font-bold" : ""}`}>
          {quiet ? event.message : eventWords(event, view, comparison)}
        </span>
      </span>
      <span className="hidden font-mono text-dim md:block">{event.type}</span>
    </>
  );
  if (quiet) return <div className={line}>{cells}</div>;
  return (
    <details className="group">
      <summary className={`plain hover:bg-panel ${line}`}>{cells}</summary>
      <div className="space-y-2 px-3 pt-1 pb-4 text-note text-dim md:pl-[8.5rem]">
        <p>
          The server wrote: <Code>{event.message || "nothing"}</Code>
        </p>
        {Object.keys(event.data ?? {}).length > 0 && (
          <pre className="whitespace-pre-wrap [overflow-wrap:anywhere]">{JSON.stringify(event.data, null, 2)}</pre>
        )}
      </div>
    </details>
  );
}

export function EventLog({
  view,
  comparison,
  events,
  lanes,
}: {
  view: ExperimentView;
  comparison: ComparisonView | null;
  events: ForkcastEvent[];
  lanes: Lane[];
}) {
  const [chatter, setChatter] = useState(true);
  if (events.length === 0) return <Nothing title="No events yet" />;
  const entries = foldLog(chatter ? events : events.filter((e) => !agentOutput(e)));
  const row = (event: ForkcastEvent) => (
    <Row event={event} view={view} comparison={comparison} lanes={lanes} />
  );
  return (
    <>
      {events.some(agentOutput) && (
        <label className="mb-2 flex min-h-11 items-center gap-3">
          <input
            type="checkbox"
            checked={chatter}
            onChange={(e) => setChatter(e.target.checked)}
            className="size-5 accent-paper"
          />
          Show what the agents printed
        </label>
      )}
      <div
        tabIndex={0}
        role="region"
        aria-label="Event log"
        className="max-h-[40rem] overflow-y-auto border-y border-rule"
      >
        <ol>
          {entries.map((entry) => {
            if (entry.kind === "event")
              return (
                <li key={entry.event.seq} className="border-b border-rule last:border-b-0">
                  {row(entry.event)}
                </li>
              );
            const first = entry.events[0];
            const last = entry.events.at(-1);
            return (
              <li key={first?.seq} className="border-b border-rule last:border-b-0">
                <details>
                  <summary className={`plain hover:bg-panel ${line}`}>
                    <span className="text-dim tabular-nums">{first?.seq}</span>
                    <span className="text-dim tabular-nums">{formatClock(last?.at)}</span>
                    <span className="flex items-start gap-2 font-bold">
                      <span aria-hidden="true" className="chevron mt-1.5" />
                      {foldWords(entry)}
                    </span>
                    <span className="hidden text-dim md:block">
                      {first?.seq} to {last?.seq}
                    </span>
                  </summary>
                  <ol className="border-t border-rule bg-panel">
                    {entry.events.map((event) => (
                      <li key={event.seq}>{row(event)}</li>
                    ))}
                  </ol>
                </details>
              </li>
            );
          })}
        </ol>
      </div>
    </>
  );
}

export function Receipts({ receipts }: { receipts: ConnectorEvidence[] }) {
  if (receipts.length === 0)
    return (
      <Nothing title="No outside service was called">
        <p>This run holds no receipt from a connector.</p>
      </Nothing>
    );
  return (
    <ul className="border-b border-rule">
      {receipts.map((r, i) => (
        <li key={r.evidence_id ?? i} className="flex gap-3 border-t border-rule py-3">
          <span className="mt-1">
            <VerdictGlyph verdict={r.outcome === "ok" ? "pass" : "fail"} />
          </span>
          <div className="min-w-0">
            <p>
              <strong>{r.provider === "model" ? "Model" : capabilityWords[r.provider].name}</strong>{" "}
              <Code>{r.operation}</Code>
              {r.status_code !== null && `, answered ${r.status_code}`}
            </p>
            <p className="text-note text-dim">
              {r.via === "sprites_gateway"
                ? "Through the Sprites connector gateway"
                : "A test double. The real service was not called"}
              , {formatMoment(r.verified_at)}.
              {r.resource_id && (
                <>
                  {" "}
                  Resource <Code>{r.resource_id}</Code>.
                </>
              )}
              {r.response_sha256 && (
                <>
                  {" "}
                  Response SHA-256 <Code>{r.response_sha256}</Code>.
                </>
              )}
            </p>
          </div>
        </li>
      ))}
    </ul>
  );
}

/** Things the server measured about the run itself, from its facts. */
function Notes({ view, events }: { view: ExperimentView; events: ForkcastEvent[] }) {
  const facts = view.facts ?? {};
  const { template_tree_before: before, template_tree_after: after } = facts;
  const together = sideBySide(view, events);
  const rows: [string, React.ReactNode][] = [];
  if (before)
    rows.push([
      "Did the original change?",
      !after ? (
        "Not checked at the end"
      ) : untouched(view) ? (
        <>
          No. Its files had the same fingerprint before and after: <Code>{String(before)}</Code>
        </>
      ) : (
        <>
          Yes. Before <Code>{String(before)}</Code>, after <Code>{String(after)}</Code>
        </>
      ),
    ]);
  if (together)
    rows.push([
      "Did fixes get written side by side?",
      together.peak > 1 ? `Yes, ${together.words}` : `No, ${together.words}`,
    ]);
  if (typeof facts.peak_live_sandboxes === "number")
    rows.push(["Most alive at once", `${facts.peak_live_sandboxes}, the original included`]);
  if (view.template)
    rows.push([
      `The ${modeWords[view.spec.mode].saved}`,
      <>
        <Code>{view.template.name}</Code>, id <Code>{view.template.sandbox_id}</Code>
      </>,
    ]);
  if (view.checkpoint)
    rows.push([
      "Checkpoint",
      <>
        <Code>{view.checkpoint.checkpoint_id}</Code>, taken {formatMoment(view.checkpoint.created_at)}
      </>,
    ]);
  const told = ["template_tree_before", "template_tree_after", "template", "parallelism", "peak_live_sandboxes"];
  const rest = Object.fromEntries(Object.entries(facts).filter(([key]) => !told.includes(key)));
  if (rows.length === 0 && Object.keys(rest).length === 0) return null;
  return (
    <section aria-labelledby="notes">
      <Heading id="notes">About the run</Heading>
      <Facts rows={rows} />
      {Object.keys(rest).length > 0 && (
        <details className="mt-3">
          <summary className="flex min-h-11 items-center text-note">Other facts the server kept</summary>
          <pre className="text-note whitespace-pre-wrap text-dim [overflow-wrap:anywhere]">
            {JSON.stringify(rest, null, 2)}
          </pre>
        </details>
      )}
    </section>
  );
}

export function LogView({
  view,
  comparison,
  events,
  lanes,
}: {
  view: ExperimentView;
  comparison: ComparisonView | null;
  events: ForkcastEvent[];
  lanes: Lane[];
}) {
  const matches = view.memory_matches ?? [];
  return (
    <div className="space-y-16">
      <section aria-labelledby="events">
        <Heading id="events" note="Everything the server recorded, in order. Times are UTC. Choose a line to see it as it was written.">
          Events
        </Heading>
        <EventLog view={view} comparison={comparison} events={events} lanes={lanes} />
      </section>
      <Notes view={view} events={events} />
      <section aria-labelledby="receipts">
        <Heading id="receipts">Receipts from outside services</Heading>
        <Receipts receipts={view.connector_evidence ?? []} />
      </section>
      <section aria-labelledby="remembered">
        <Heading id="remembered" note="Failures from earlier experiments that shaped this one.">
          Remembered failures
        </Heading>
        {matches.length ? (
          <Matches matches={matches} />
        ) : (
          <Nothing title="No earlier failure was used in this run" />
        )}
      </section>
    </div>
  );
}
