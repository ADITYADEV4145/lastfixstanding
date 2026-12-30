import type { ApiError } from "@/api/client";

export function Loading({ what }: { what: string }) {
  return (
    <p role="status" className="py-10 text-dim">
      <span className="working">Loading {what}…</span>
    </p>
  );
}

export function Problem({ error, retry }: { error: ApiError; retry?: () => void }) {
  return (
    <div role="alert" className="max-w-2xl border-l-4 border-fail bg-panel px-5 py-4">
      <p className="font-bold">
        {error.offline ? "The Forkcast server did not answer" : "That did not work"}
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
    <div className="max-w-2xl border-l-4 border-edge bg-panel px-5 py-4">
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
      <h2 id={id} className="figure text-[1.75rem]">
        {children}
      </h2>
      {note && <p className="mt-2 max-w-[68ch] text-dim">{note}</p>}
    </div>
  );
}

export function Facts({ rows }: { rows: [string, React.ReactNode][] }) {
  return (
    <dl className="grid grid-cols-1 border-b border-rule sm:grid-cols-[minmax(8rem,auto)_minmax(0,1fr)]">
      {rows.map(([name, value]) => (
        <div key={name} className="contents">
          <dt className="border-t border-rule pt-2 text-sm leading-6 text-dim sm:pr-8 sm:pb-2">{name}</dt>
          <dd className="min-w-0 pb-2 sm:border-t sm:border-rule sm:pt-2">
            {value}
          </dd>
        </div>
      ))}
    </dl>
  );
}

export const Code = ({ children }: { children: React.ReactNode }) => (
  <code className="font-mono text-[0.8125rem] break-all">{children}</code>
);
