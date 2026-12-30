import type { Verdict } from "@/api/types";
import type { LaneTone } from "@/lib/lanes";
import { verdictWords } from "@/lib/words";

const verdictTone: Record<Verdict, string> = {
  pass: "text-pass",
  fail: "text-fail",
  unknown: "text-hold",
  unsupported: "text-hold",
  infra_error: "text-hold",
};

const shapes: Record<Verdict, React.ReactNode> = {
  pass: (
    <>
      <circle cx="8" cy="8" r="7" fill="currentColor" />
      <path d="M4.5 8.2 7 10.6l4.6-5" stroke="var(--color-ink)" strokeWidth="1.8" fill="none" />
    </>
  ),
  fail: (
    <>
      <path d="M1.5 1.5h13v13h-13z" fill="currentColor" />
      <path d="m4.8 4.8 6.4 6.4m0-6.4-6.4 6.4" stroke="var(--color-ink)" strokeWidth="1.8" />
    </>
  ),
  unknown: (
    <>
      <circle cx="8" cy="8" r="6.2" fill="none" stroke="currentColor" strokeWidth="1.6" />
      <path d="M6 6.3a2 2 0 1 1 2.9 1.8c-.6.3-.9.6-.9 1.3" stroke="currentColor" strokeWidth="1.5" fill="none" />
      <circle cx="8" cy="11.4" r=".9" fill="currentColor" />
    </>
  ),
  unsupported: (
    <>
      <circle cx="8" cy="8" r="6.2" fill="none" stroke="currentColor" strokeWidth="1.6" />
      <path d="M4 12 12 4" stroke="currentColor" strokeWidth="1.6" />
    </>
  ),
  infra_error: (
    <>
      <path d="M8 1.6 15 14H1z" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round" />
      <path d="M8 6v4" stroke="currentColor" strokeWidth="1.6" />
      <circle cx="8" cy="12" r=".9" fill="currentColor" />
    </>
  ),
};

export function VerdictGlyph({ verdict, size = 16 }: { verdict: Verdict; size?: number }) {
  return (
    <svg
      viewBox="0 0 16 16"
      width={size}
      height={size}
      aria-hidden="true"
      className={`shrink-0 ${verdictTone[verdict]}`}
    >
      {shapes[verdict]}
    </svg>
  );
}

export function VerdictLabel({ verdict }: { verdict: Verdict }) {
  return (
    <span className="inline-flex items-center gap-2 font-bold">
      <VerdictGlyph verdict={verdict} />
      {verdictWords[verdict]}
    </span>
  );
}

export const toneColor: Record<LaneTone, string> = {
  base: "var(--color-base)",
  blue: "var(--color-blue)",
  violet: "var(--color-violet)",
  rose: "var(--color-rose)",
};

export const toneDash: Record<LaneTone, string | undefined> = {
  base: undefined,
  blue: undefined,
  violet: "9 4",
  rose: "2 4",
};

/** Each timeline keeps its letter everywhere, so the colour never has to carry the identity. */
export function LaneTag({ tag, tone, small }: { tag: string; tone: LaneTone; small?: boolean }) {
  return (
    <span
      className={`figure inline-flex shrink-0 items-center justify-center rounded-sm border-2 ${
        small ? "size-6 text-sm" : "size-8 text-lg"
      }`}
      style={{ borderColor: toneColor[tone] }}
    >
      {tag}
    </span>
  );
}

export function Mark({ size = 30 }: { size?: number }) {
  return (
    <svg viewBox="0 0 32 32" width={size} height={size} aria-hidden="true" fill="none">
      <path d="M4 16h13" stroke="var(--color-base)" strokeWidth="3" />
      <path d="M4 16c6 0 4 9.5 9 9.5h4" stroke="var(--color-base)" strokeWidth="3" />
      <path d="M4 16c6 0 4-9.5 9-9.5h19" stroke="var(--color-blue)" strokeWidth="3" />
      <path d="M22 1v3m0 5v22" stroke="var(--color-paper)" strokeWidth="3" />
      <circle cx="4" cy="16" r="4" fill="var(--color-paper)" />
    </svg>
  );
}
