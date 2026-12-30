import type { ApiError } from "@/api/client";
import { NAME } from "@/lib/brand";
import { VerdictGlyph } from "./glyphs";

export function Loading({ what }: { what: string }) {
  return (
    <p role="status" className="later py-10 text-dim">
      <span className="working">Loading {what}…</span>
    </p>
  );
}

export function Problem({ error, retry }: { error: ApiError; retry?: () => void }) {
  return (
    <div role="alert" className="max-w-2xl border-t border-fail pt-4">
      <p className="flex items-center gap-2 font-bold">
        <VerdictGlyph verdict="fail" />
        {error.offline ? `The ${NAME} server did not answer` : "That did not work"}
      </p>
      <p className="mt-1 text-dim">
        {error.offline ? "Check your connection, or whether the server is running." : error.message}
      </p>
      {retry && (
        <button type="button" onClick={retry} className="button mt-4">
          Try again
        </button>
      )}
    </div>
  );
}

export function Nothing({ title, children }: { title: string; children?: React.ReactNode }) {
  return (
    <div className="max-w-2xl">
      <p className="font-bold">{title}</p>
      {children && <div className="mt-1 text-dim">{children}</div>}
    </div>
  );
}

export function Heading({
  children,
  note,
  id,
}: {
  children: React.ReactNode;
  note?: React.ReactNode;
  id?: string;
}) {
  return (
    <div className="mb-4">
      <h2 id={id} className="figure text-head-m">
        {children}
      </h2>
      {note && <p className="mt-1 max-w-[68ch] text-dim">{note}</p>}
    </div>
  );
}

export function Facts({ rows }: { rows: [string, React.ReactNode][] }) {
  return (
    <dl className="grid grid-cols-1 border-b border-rule sm:grid-cols-[minmax(8.5rem,auto)_minmax(0,1fr)]">
      {rows.map(([name, value]) => (
        <div key={name} className="contents">
          <dt className="border-t border-rule pt-2 text-note leading-6 text-dim sm:pr-4 sm:pb-2">{name}</dt>
          <dd className="min-w-0 pb-2 sm:border-t sm:border-rule sm:pt-2">
            {value}
          </dd>
        </div>
      ))}
    </dl>
  );
}

export const Code = ({ children }: { children: React.ReactNode }) => (
  <code className="font-mono text-note [overflow-wrap:anywhere]">{children}</code>
);

export const Command = ({ children }: { children: string }) => (
  <pre
    tabIndex={0}
    role="region"
    aria-label="Command"
    className="mt-2 overflow-x-auto border border-rule bg-ink p-3 font-mono text-note"
  >
    {children}
  </pre>
);
