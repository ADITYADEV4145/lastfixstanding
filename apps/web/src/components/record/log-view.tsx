"use client";

import { useState } from "react";
import type { ConnectorEvidence, ExperimentView, ForkcastEvent } from "@/api/types";
import { formatClock, formatMoment, formatSeconds } from "@/lib/format";
import type { Lane } from "@/lib/lanes";
import { capabilityWords, modeWords } from "@/lib/words";
import { LaneTag, VerdictGlyph } from "../glyphs";
import { Matches } from "../matches";
import { Code, Facts, Heading, Nothing } from "../states";

const agentOutput = (e: ForkcastEvent) => e.type === "worker.log";

export function EventLog({ events, lanes }: { events: ForkcastEvent[]; lanes: Lane[] }) {
  const [chatter, setChatter] = useState(true);
  const shown = chatter ? events : events.filter((e) => !agentOutput(e));
  if (events.length === 0) return <Nothing title="No events yet" />;
  return (
    <>
      {events.some(agentOutput) && (
        <label className="mb-3 flex min-h-11 items-center gap-3 text-sm">
          <input
            type="checkbox"
            checked={chatter}
            onChange={(e) => setChatter(e.target.checked)}
            className="size-5 accent-paper"
          />
          Show the agents&apos; own output
        </label>
      )}
      <div
        tabIndex={0}
        role="region"
        aria-label="Event log"
        className="max-h-[36rem] overflow-y-auto border border-rule"
      >
        <ol>
          {shown.map((event) => {
            const lane = lanes.find((l) => l.id === event.candidate_id);
            const data = Object.keys(event.data ?? {}).length > 0 ? event.data : null;
            return (
              <li
                key={event.seq}
                className="grid grid-cols-[2.5rem_4.75rem_minmax(0,1fr)] gap-x-2 border-b border-rule px-3 py-2 text-sm last:border-b-0"
              >
                <span className="font-mono text-xs leading-6 text-dim">{event.seq}</span>
                <span className="font-mono text-xs leading-6 text-dim">{formatClock(event.at)}</span>
                <div className="min-w-0">
                  <p className="flex items-start gap-2">
                    {lane && <LaneTag tag={lane.tag} tone={lane.tone} small />}
                    <span className={`min-w-0 whitespace-pre-wrap ${agentOutput(event) ? "font-mono text-xs leading-6" : ""}`}>
                      {event.message || event.type}
                    </span>
                  </p>
                  {data ? (
                    <details>
                      <summary className="inline-flex min-h-6 items-center text-xs text-dim">
                        {event.type}
                      </summary>
                      <pre className="mt-1 text-xs whitespace-pre-wrap text-dim [overflow-wrap:anywhere]">
                        {JSON.stringify(data, null, 2)}
                      </pre>
                    </details>
                  ) : (
                    <p className="text-xs leading-6 text-dim">{event.type}</p>
                  )}
                </div>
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
            <p className="text-sm text-dim">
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

const same = (a: unknown, b: unknown) => typeof a === "string" && a === b;

/** Things the server measured about the run itself, from its facts. */
function Notes({ view, events }: { view: ExperimentView; events: ForkcastEvent[] }) {
  const facts = view.facts ?? {};
  const { template_tree_before: before, template_tree_after: after } = facts;
  const measured = facts.parallelism ?? events.findLast((e) => e.data?.peak_parallel_workers)?.data;
  const overlap = (typeof measured === "object" && measured ? measured : {}) as Record<string, unknown>;
  const peak = overlap.peak_parallel_workers;
  const seconds = overlap.overlap_seconds;
  const rows: [string, React.ReactNode][] = [];
  if (before)
    rows.push([
      "Did the original change?",
      !after ? (
        "Not checked at the end"
      ) : same(before, after) ? (
        <>
          No. Its files had the same fingerprint before and after: <Code>{String(before)}</Code>
        </>
      ) : (
        <>
          Yes. Before <Code>{String(before)}</Code>, after <Code>{String(after)}</Code>
        </>
      ),
    ]);
  if (typeof peak === "number")
    rows.push([
      "Did fixes get written side by side?",
      peak > 1
        ? `Yes, up to ${peak} at once${typeof seconds === "number" ? `, for ${formatSeconds(seconds)}` : ""}`
        : "No, one after the other",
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
          <summary className="flex min-h-11 items-center text-sm">Other facts the server kept</summary>
          <pre className="text-xs whitespace-pre-wrap text-dim [overflow-wrap:anywhere]">
            {JSON.stringify(rest, null, 2)}
          </pre>
        </details>
      )}
    </section>
  );
}

export function LogView({
  view,
  events,
  lanes,
}: {
  view: ExperimentView;
  events: ForkcastEvent[];
  lanes: Lane[];
}) {
  const matches = view.memory_matches ?? [];
  return (
    <div className="space-y-14">
      <section aria-labelledby="events">
        <Heading id="events" note="Everything the server recorded, in order. Times are UTC.">
          Events
        </Heading>
        <EventLog events={events} lanes={lanes} />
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
