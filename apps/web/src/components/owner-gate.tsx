"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { type FormEvent, useState } from "react";
import { api, type ApiError, toApiError } from "@/api/client";
import { useLoad } from "@/hooks/use-load";
import { Loading, Problem } from "./states";

function SignIn({ onDone }: { onDone: () => void }) {
  const [passphrase, setPassphrase] = useState("");
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.signIn(passphrase);
      onDone();
    } catch (e) {
      setError(toApiError(e));
      setBusy(false);
    }
  };
  return (
    <div className="max-w-md">
      <h1 className="figure text-[2.5rem]">Owner sign-in</h1>
      <p className="mt-3 text-dim">
        Experiments create real computers and can cost money, so only the owner can plan or start
        one. <Link href="/">The recorded run</Link> is open to everyone.
      </p>
      <form onSubmit={submit} className="mt-6 space-y-4">
        <label className="block">
          <span className="mb-1 block font-bold">Passphrase</span>
          <input
            className="field"
            type="password"
            autoComplete="current-password"
            required
            minLength={12}
            maxLength={200}
            value={passphrase}
            onChange={(e) => setPassphrase(e.target.value)}
            aria-describedby={error ? "sign-in-error" : undefined}
          />
        </label>
        {error && (
          <p id="sign-in-error" role="alert" className="border-l-4 border-fail pl-3">
            {error.offline ? "The Forkcast server did not answer." : error.message}
          </p>
        )}
        <button type="submit" className="button button-main" disabled={busy}>
          {busy ? "Signing in…" : "Sign in"}
        </button>
      </form>
    </div>
  );
}

export function OwnerGate({ children }: { children: React.ReactNode }) {
  const path = usePathname();
  const session = useLoad("session", api.session);
  const [error, setError] = useState<ApiError | null>(null);
  return (
    <div className="mx-auto max-w-[84rem] px-4 pt-6 pb-20 sm:px-8">
      {session.loading && <Loading what="your session" />}
      {session.error && <Problem error={session.error} retry={session.reload} />}
      {session.data?.owner === false && (
        <div className="pt-6">
          <SignIn onDone={session.reload} />
        </div>
      )}
      {session.data?.owner && (
        <>
          <div className="mb-8 flex flex-wrap items-center gap-x-6 text-sm">
            <nav aria-label="Workspace" className="flex gap-6">
              {[
                { href: "/workspace", label: "Experiments" },
                { href: "/memory", label: "Failure memory" },
              ].map(({ href, label }) => (
                <Link
                  key={href}
                  href={href}
                  aria-current={path === href ? "page" : undefined}
                  className="flex min-h-11 items-center text-dim hover:text-paper aria-[current]:font-bold aria-[current]:text-paper"
                >
                  {label}
                </Link>
              ))}
            </nav>
            <button
              type="button"
              className="link ml-auto min-h-11"
              onClick={() =>
                api.signOut().then(session.reload, (e: unknown) => setError(toApiError(e)))
              }
            >
              Sign out
            </button>
          </div>
          {error && <Problem error={error} />}
          {children}
        </>
      )}
    </div>
  );
}
