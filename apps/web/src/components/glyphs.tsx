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

/** The bare shape, 16 units wide, for use inside another drawing. */
export const VerdictShape = ({ verdict }: { verdict: Verdict }) => <>{shapes[verdict]}</>;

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
  slate: "var(--color-slate)",
  blue: "var(--color-blue)",
  violet: "var(--color-violet)",
  rose: "var(--color-rose)",
};

export const toneDash: Record<LaneTone, string | undefined> = {
  slate: undefined,
  blue: undefined,
  violet: "8 3",
  rose: "3 3",
};

const tagSizes = { xs: "size-5 text-note", sm: "size-6 text-body", md: "size-7 text-lead", lg: "size-8 text-lead" };

/** Each timeline keeps its letter everywhere, so the colour never has to carry the identity. */
export function LaneTag({ tag, tone, size = "md" }: { tag: string; tone: LaneTone; size?: keyof typeof tagSizes }) {
  return (
    <span
      className={`figure inline-flex shrink-0 items-center justify-center rounded-sm border-2 bg-ink leading-none text-paper ${tagSizes[size]}`}
      style={{ borderColor: toneColor[tone] }}
    >
      {tag}
    </span>
  );
}

/** One saved box, two branches: one carries on, one stops. */
export function Mark({ size = 32 }: { size?: number }) {
  return (
    <svg viewBox="0 0 32 32" width={size} height={size} aria-hidden="true" fill="none">
      <path d="M8 16C16 16 11 6 19 6h13" stroke="var(--color-paper)" strokeWidth="4" />
      <path d="M8 16c8 0 3 8 12 8" stroke="var(--color-paper)" strokeWidth="4" />
      <path d="M20 20h8v8h-8z" fill="var(--color-fail)" />
      <path d="M2 12h10v8H2z" fill="var(--color-paper)" />
    </svg>
  );
}
