"use client";

import { useState } from "react";
import type { ConnectorEvidence, FailureMatch, ForkcastEvent } from "@/api/types";
import { formatClock, formatMoment } from "@/lib/format";
import type { Lane } from "@/lib/lanes";
import { capabilityWords } from "@/lib/words";
import { LaneTag, VerdictGlyph } from "../glyphs";
import { Matches } from "../matches";
import { Code, Heading, Nothing } from "../states";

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

export function LogView({
  events,
  lanes,
  receipts,
  matches,
}: {
  events: ForkcastEvent[];
  lanes: Lane[];
  receipts: ConnectorEvidence[] | null;
  matches: FailureMatch[] | null;
}) {
  return (
    <div className="space-y-14">
      <section aria-labelledby="events">
        <Heading id="events" note="Everything the server recorded, in order. Times are UTC.">
          Events
        </Heading>
        <EventLog events={events} lanes={lanes} />
      </section>
      {receipts && (
        <section aria-labelledby="receipts">
          <Heading id="receipts">Receipts from outside services</Heading>
          <Receipts receipts={receipts} />
        </section>
      )}
      {matches && (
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
      )}
    </div>
  );
}
