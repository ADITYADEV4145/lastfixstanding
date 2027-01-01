import type { Budget } from "@/api/types";

export function Labelled({
  label,
  hint,
  children,
}: {
  label: string;
  hint?: string;
  children: React.ReactNode;
}) {
  return (
    <label className="block min-w-0">
      <span className="block font-bold">{label}</span>
      {hint && <span className="block text-note text-dim">{hint}</span>}
      <span className="mt-1.5 block">{children}</span>
    </label>
  );
}

/** Fits the three Sprites of the Fly.io Free plan, the hub included, and a slow free model. */
export const startingBudget: Budget = {
  max_candidates: 2,
  max_refinement_rounds: 0,
  max_live_sandboxes: 2,
  max_concurrent_workers: 2,
  per_worker_seconds: 580,
  wall_clock_seconds: 2400,
  max_model_usd: 0,
};

const limits: {
  key: keyof Budget;
  label: string;
  min: number;
  max: number;
  step?: string;
}[] = [
  { key: "max_candidates", label: "Fixes to try", min: 1, max: 3 },
  { key: "max_live_sandboxes", label: "Computers at once", min: 1, max: 8 },
  { key: "max_concurrent_workers", label: "Agents at once", min: 1, max: 3 },
  { key: "per_worker_seconds", label: "Seconds for each agent", min: 30, max: 580 },
  { key: "wall_clock_seconds", label: "Seconds in total", min: 60, max: 3600 },
  { key: "max_model_usd", label: "Model spending limit, US dollars", min: 0, max: 20, step: "0.01" },
];

export function Limits({
  budget,
  onChange,
  fixed = [],
}: {
  budget: Budget;
  onChange: (budget: Budget) => void;
  /** Limits that this kind of experiment does not leave open. */
  fixed?: (keyof Budget)[];
}) {
  return (
    <details className="border-y border-rule">
      <summary className="flex min-h-12 items-center font-bold">Limits</summary>
      <div className="grid grid-cols-1 gap-4 pt-1 pb-5 sm:grid-cols-2">
        {limits
          .filter(({ key }) => !fixed.includes(key))
          .map(({ key, label, min, max, step }) => (
            <Labelled key={key} label={label} hint={`${min} to ${max.toLocaleString("en-US")}`}>
              <input
                className="field"
                type="number"
                required
                min={min}
                max={max}
                step={step}
                value={budget[key]}
                onChange={(e) => onChange({ ...budget, [key]: e.target.valueAsNumber || 0 })}
              />
            </Labelled>
          ))}
      </div>
    </details>
  );
}
