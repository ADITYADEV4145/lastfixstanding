import type { Run } from "@/lib/run";
import type { Mark } from "@/lib/run";
import { MarkShape } from "./lane";

const three = (verdict: "pass" | "fail" | "infra_error", late = false): Mark => ({
  trials: [verdict, verdict, verdict],
  worst: verdict,
  late,
});

/** What the marks mean. Only the ones that this run uses. */
export function Legend({ run, upright = false }: { run: Run; upright?: boolean }) {
  const marks = run.lanes.flatMap((l) => l.marks);
  const trials = marks[0]?.trials.length ?? 3;
  // On a line that runs down the page, the marks lie across it.
  const turn = upright ? "matrix(0 1 1 0 0 0)" : undefined;
  const sample = (mark: Mark) => (
    <g transform={turn}>
      <MarkShape mark={mark} at={12} across={11.5} pitch={24} tone="slate" size={18} />
    </g>
  );
  const keys: [string, React.ReactNode, boolean][] = [
    [
      "Patch, the only thing that travels",
      <g key="p" transform="translate(4 4)">
        <path d="M0 0h16v16H0z" fill="var(--color-paper)" />
        <path d="M4 5.5h8M4 10.5h5" stroke="var(--color-ink)" strokeWidth="2" />
      </g>,
      run.lanes.some((l) => l.writing === "done"),
    ],
    [
      "Fresh fork",
      <circle key="f" cx="12" cy="11.5" r="4.5" stroke="var(--color-paper)" strokeWidth="2" />,
      run.lanes.some((l) => l.forks.length > 0),
    ],
    ["Passed", sample(three("pass")), marks.some((m) => m.worst === "pass")],
    [
      trials > 1 ? "Failed, one bar for each trial" : "Failed",
      sample(three("fail")),
      marks.some((m) => m.worst === "fail"),
    ],
    ["Failed too, after the line had stopped", sample(three("fail", true)), marks.some((m) => m.late && m.worst === "fail")],
    [
      "Could not run",
      sample(three("infra_error")),
      marks.some((m) => m.worst && m.worst !== "pass" && m.worst !== "fail"),
    ],
    [
      "Not run",
      <path key="n" transform={turn} d="M8 11.5h8" stroke="var(--color-edge)" strokeWidth="1.5" />,
      run.over && run.lanes.some((l) => l.reach + l.forks.length > 0 && l.marks.some((m) => !m.worst)),
    ],
  ];
  const used = keys.filter(([, , on]) => on);
  if (used.length === 0) return null;
  return (
    <ul className="flex flex-wrap gap-x-6 gap-y-2 text-note text-dim">
      {used.map(([name, shape]) => (
        <li key={name} className="flex items-center gap-2">
          <svg width="24" height="24" viewBox="0 0 24 24" fill="none" aria-hidden="true">
            {shape}
          </svg>
          {name}
        </li>
      ))}
    </ul>
  );
}
