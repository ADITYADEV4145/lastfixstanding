export const NOT_MEASURED = "not measured";

const day = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "long",
  year: "numeric",
  timeZone: "UTC",
});
const clock = new Intl.DateTimeFormat("en-GB", {
  hour: "2-digit",
  minute: "2-digit",
  timeZone: "UTC",
});
const clockSeconds = new Intl.DateTimeFormat("en-GB", {
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  timeZone: "UTC",
});

const date = (value: string | null | undefined) => {
  const parsed = value ? new Date(value) : null;
  return parsed && !Number.isNaN(parsed.getTime()) ? parsed : null;
};

export function formatMoment(value: string | null | undefined): string {
  const at = date(value);
  return at ? `${day.format(at)}, ${clock.format(at)} UTC` : "time not recorded";
}

/** Hours and minutes, for a moment on the same day. */
export function formatTime(value: string | null | undefined): string {
  const at = date(value);
  return at ? `${clock.format(at)} UTC` : "";
}

export function formatClock(value: string | null | undefined): string {
  const at = date(value);
  return at ? clockSeconds.format(at) : "--:--:--";
}

export function formatSpan(from?: string | null, to?: string | null): string {
  const start = date(from);
  const end = date(to);
  return start && end ? formatSeconds((end.getTime() - start.getTime()) / 1000) : NOT_MEASURED;
}

export function formatSeconds(seconds: number): string {
  if (seconds < 1) return `${Math.round(seconds * 1000)} ms`;
  if (seconds < 60) return `${seconds < 10 ? seconds.toFixed(1) : Math.round(seconds)} s`;
  const whole = Math.round(seconds);
  const rest = whole % 60;
  return rest ? `${Math.floor(whole / 60)} min ${rest} s` : `${whole / 60} min`;
}

/** Minutes and seconds, for a running clock. */
export function formatElapsed(seconds: number): string {
  const whole = Math.max(0, Math.floor(seconds));
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, "0")}`;
}

export function formatNumber(value: number | null | undefined, unit = ""): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return NOT_MEASURED;
  const digits = Number.isInteger(value) || Math.abs(value) >= 100 ? 0 : 1;
  const text = value.toLocaleString("en-US", { maximumFractionDigits: digits });
  return unit ? `${text} ${unit}` : text;
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

export const shortHash = (hash: string, length = 10) => hash.slice(0, length);

export const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

export function joinWords(items: string[]): string {
  if (items.length < 2) return items.join("");
  return `${items.slice(0, -1).join(", ")} and ${items.at(-1)}`;
}

export const sentence = (text: string) => (text ? `${text[0]?.toUpperCase()}${text.slice(1)}` : text);

export const timesEach = (n: number) => `${n === 1 ? "once" : n === 2 ? "twice" : `${n} times`} each`;

export const lowerFirst = (text: string) => (text ? `${text[0]?.toLowerCase()}${text.slice(1)}` : text);

/** Issues are written in Markdown. This drops the marks and keeps every word. */
export const plainText = (markdown: string) =>
  markdown
    .replace(/\*\*(.+?)\*\*/g, "$1")
    .replace(/^#{1,6}\s+/gm, "")
    .replace(/`([^`\n]+)`/g, "$1")
    .replace(/^[-*] /gm, "\u2022 ");

/** Whole sentences from the start of a text, as many as fit. Never a cut one, unless it is the first. */
export function opening(text: string, most: number): string {
  const flat = (text.split(/\n\s*\n/)[0] ?? "").replace(/\s+/g, " ").trim();
  if (flat.length <= most) return flat;
  const ends = [...flat.matchAll(/[.!?](?=\s)/g)].map((m) => m.index + 1);
  const end = ends.findLast((e) => e <= most) ?? ends[0] ?? flat.length;
  return flat.slice(0, end);
}

/** Names of forks differ at the end, so a long one loses its middle. */
export const shortName = (name: string, most = 26) =>
  name.length <= most ? name : `${name.slice(0, most > 20 ? 12 : 10)}\u2026${name.slice((most > 20 ? 12 : 10) + 1 - most)}`;

/** The evaluator writes "-19" with a hyphen and "1 orders". The facts stay as they are. */
export const tidy = (text: string) =>
  text
    .replace(/(^|[\s(])-(?=\d)/g, `$1${MINUS}`)
    .replace(/(?<![\d.,\u2212])1 ((?:confirmed |live )?)(order|charge)s\b/g, "1 $1$2");

export const MINUS = "\u2212";
