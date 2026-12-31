"use client";

import { type FormEvent, useId, useRef, useState } from "react";
import { api, type ApiError, toApiError } from "@/api/client";
import type { Challenge } from "@/api/types";
import { NAME } from "@/lib/brand";
import { VerdictGlyph } from "../glyphs";

const examples = [
  "Put the item aside while the buyer pays, and free it again if they do not finish.",
  "Take everyone\u2019s money first, then refund the buyers who came too late.",
  "Let buyers in one at a time, so nobody can grab the same item.",
];

const LEAST = 20;
const MOST = 400;
const lengthOf = (text: string) => [...text.trim()].length;

export function problemWith(error: ApiError): string {
  if (error.offline) return `The ${NAME} server did not answer. Your text is still here, so you can try again.`;
  switch (error.code) {
    case "invite":
      return "That invite code is not right. Check it and send the challenge again.";
    case "challenges_closed":
      return "Challenges are closed at the moment. Nothing was sent.";
    case "challenges_full":
      return "There are enough challenges for today. Try again tomorrow.";
    default:
      return error.message;
  }
}

const takeFocus = (element: HTMLElement | null) => element?.focus();

export function Queued({ challenge, onAgain }: { challenge: Challenge; onAgain: () => void }) {
  return (
    <div className="mt-6 max-w-2xl">
      <h3 ref={takeFocus} tabIndex={-1} className="figure scroll-mt-16 text-head-m outline-none">
        Your challenge is waiting
      </h3>
      <blockquote className="mt-3 border-y border-rule py-4 [overflow-wrap:anywhere]">
        <p>{challenge.text}</p>
        {challenge.name && <p className="mt-1 text-note text-dim">{challenge.name}</p>}
      </blockquote>
      <p className="mt-3">
        Nothing has run. The fight starts only if the owner reads your sentence and approves the plan for it.
      </p>
      <button type="button" className="button mt-5" onClick={onAgain}>
        Write another one
      </button>
    </div>
  );
}

export function ChallengeForm() {
  const id = useId();
  const [text, setText] = useState("");
  const [name, setName] = useState("");
  const [invite, setInvite] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [sent, setSent] = useState<Challenge | null>(null);
  const sentenceField = useRef<HTMLTextAreaElement>(null);
  const inviteField = useRef<HTMLInputElement>(null);
  const long = lengthOf(text);
  const badInvite = error?.code === "invite";

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const signed = name.trim();
      setSent(await api.challenge({ text: text.trim(), invite: invite.trim(), ...(signed && { name: signed }) }));
      setText("");
    } catch (e) {
      const failure = toApiError(e);
      setError(failure);
      if (failure.code === "invite") inviteField.current?.focus();
    } finally {
      setBusy(false);
    }
  };

  if (sent) return <Queued challenge={sent} onAgain={() => setSent(null)} />;

  return (
    <form onSubmit={submit} className="mt-6 max-w-2xl space-y-6">
      <div>
        <label htmlFor={`${id}-text`} className="block font-bold">
          Your fix, in one sentence
        </label>
        <p id={`${id}-hint`} className="text-note text-dim">
          No code needed. Say what the shop should do differently. {LEAST} to {MOST} characters.
        </p>
        <textarea
          ref={sentenceField}
          id={`${id}-text`}
          className="field mt-1.5 min-h-28"
          required
          maxLength={MOST}
          aria-describedby={`${id}-hint ${id}-count`}
          value={text}
          onChange={(e) => {
            setText(e.target.value);
            const length = lengthOf(e.target.value);
            e.target.setCustomValidity(
              length > 0 && length < LEAST ? `Write at least ${LEAST} characters. So far it is ${length}.` : "",
            );
          }}
        />
        <p id={`${id}-count`} className="text-note text-dim">
          {long} of {MOST} characters{long > 0 && long < LEAST && `, ${LEAST - long} more needed`}
        </p>
        <p id={`${id}-examples`} className="mt-3">
          Or start from one of these
        </p>
        <ul aria-labelledby={`${id}-examples`} className="mt-2 space-y-2">
          {examples.map((example) => (
            <li key={example}>
              <button
                type="button"
                className="button w-full justify-start text-left"
                onClick={() => {
                  setText(example);
                  sentenceField.current?.setCustomValidity("");
                  sentenceField.current?.focus();
                }}
              >
                {example}
              </button>
            </li>
          ))}
        </ul>
      </div>
      <div className="grid grid-cols-1 gap-6 sm:grid-cols-2">
        <div>
          <label htmlFor={`${id}-name`} className="block font-bold">
            Your name
          </label>
          <p id={`${id}-name-hint`} className="text-note text-dim">
            Optional. The owner sees it.
          </p>
          <input
            id={`${id}-name`}
            className="field mt-1.5"
            maxLength={40}
            autoComplete="nickname"
            aria-describedby={`${id}-name-hint`}
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        </div>
        <div>
          <label htmlFor={`${id}-invite`} className="block font-bold">
            Invite code
          </label>
          <p id={`${id}-invite-hint`} className="text-note text-dim">
            From the owner. At least 8 characters.
          </p>
          <input
            ref={inviteField}
            id={`${id}-invite`}
            className="field mt-1.5"
            required
            minLength={8}
            maxLength={64}
            autoComplete="off"
            autoCapitalize="none"
            spellCheck={false}
            aria-invalid={badInvite || undefined}
            aria-describedby={`${id}-invite-hint${badInvite ? ` ${id}-error` : ""}`}
            value={invite}
            onChange={(e) => setInvite(e.target.value)}
          />
        </div>
      </div>
      {error && (
        <p id={`${id}-error`} role="alert" className="flex items-start gap-2">
          <span className="mt-1">
            <VerdictGlyph verdict="fail" />
          </span>
          {problemWith(error)}
        </p>
      )}
      <div>
        <button type="submit" className="button button-main" disabled={busy}>
          {busy ? "Sending…" : "Send the challenge"}
        </button>
        <p className="mt-2 text-note text-dim">
          Sending starts nothing. Your challenge waits until the owner approves the fight.
        </p>
      </div>
    </form>
  );
}
