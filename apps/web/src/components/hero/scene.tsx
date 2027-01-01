"use client";

import { type CSSProperties, useEffect, useRef, useState } from "react";
import { Art } from "./art";
import { firstOf, frames, last, lengthOf, type Look, steps } from "./frames";

const vars = (values: Record<`--${string}`, string | number>) => values as CSSProperties;

const fixes = [
  { name: "Take stock, then pay", code: ["taken = conn.execute(", "  (quantity, item_id, …),", ")", "return taken.rowcount == 1"] },
  { name: "Hold, then confirm", code: ["store.release_expired(conn)", "if order is None:", "  return error(", '    409, "sold_out")'] },
  { name: "One till", code: ["till = threading.Lock()", "", "with till:", "  return sell(body)"] },
];

const bars = [[62, 0], [48, 12], [70, 12], [36, 0], [56, 0]] as const;
const paper = ["var(--color-blue)", "var(--color-sun)", "#ef6a51", "#fff"];
// Scattered by arithmetic, so that the server and the browser draw the same picture.
const scatter = (i: number, by: number, range: number) => (i * by) % range;
const confetti = Array.from({ length: 26 }, (_, i) => ({
  "--i": i,
  "--x": (i % 2 ? 1 : -1) * (70 + scatter(i, 37, 96)),
  "--y": scatter(i, 29, 80) - 30,
}));
const flakes = Array.from({ length: 28 }, (_, i) => ({
  left: `${1 + scatter(i, 41, 98)}%`,
  top: `${scatter(i, 23, 60)}%`,
  ...vars({ "--i": i, "--s": [4, 5, 7][i % 3] ?? 4 }),
}));

function Crowd({ of }: { of: number }) {
  return (
    <div className="crowd">
      {Array.from({ length: 15 }, (_, i) => {
        const back = i < 8;
        const at = { x: back ? i * 37 : (i - 8) * 37 + 18, y: back ? 0 : 27 };
        return (
          <span
            key={i}
            className="p"
            style={{ left: `calc(${at.x} * var(--u))`, top: `calc(${at.y} * var(--u))`, ...vars({ "--i": i }) }}
          >
            <Art name={`p${String(((i * 4 + of * 5) % 15) + 1).padStart(2, "0")}`} />
          </span>
        );
      })}
    </div>
  );
}

function Computer({ at, look, said, rush, pair }: { at: number; look: Look; said: string; rush: boolean; pair: boolean }) {
  const fix = fixes[at];
  return (
    <div className={`ch c${at + 1} ${rush ? "rush" : ""} ${pair ? "pair" : ""}`} data-v={look}>
      <p className="lab">
        <b>{fix?.name}</b>
        <span className="st">{said}</span>
      </p>
      {at === 2 && <Art name="calm" className="twin" />}
      <i className="shade" />
      <div className="body">
        <Art name="calm" className="pose calm" />
        <Art name="type" className="pose type" />
        <div className="bars">
          {bars.map(([width, left], i) => (
            <i key={i} style={{ width: `${width}%`, marginLeft: `${left}%`, ...vars({ "--i": i }) }} />
          ))}
        </div>
        <Art name="dead" className="pose dead" />
        <Art name="win" className="pose win" />
      </div>
      <pre className="code">
        {fix?.code.map((line, i) => (
          <span key={i} className="ln" style={vars({ "--i": i })}>
            {line || " "}
          </span>
        ))}
      </pre>
      {at === 1 &&
        confetti.map((c, i) => <i key={i} className="cf" style={{ background: paper[i % 4], ...vars(c) }} />)}
      <Crowd of={at + 1} />
    </div>
  );
}

const Bolt = ({ side }: { side: "b1" | "b2" }) => (
  <svg className={`bolt ${side}`} viewBox="0 0 60 120">
    <path
      d="M34 6L10 62h18l-8 50 32-62H34L46 6z"
      fill="var(--color-sun)"
      stroke="#f3b23a"
      strokeWidth="5"
      strokeLinejoin="round"
    />
  </svg>
);

/** The story of one run as a moving picture, with a button for each part of it. */
export function Scene() {
  const [index, setIndex] = useState<number | null>(null);
  const [mode, setMode] = useState<"still" | "part" | "all">("still");
  const [seen, setSeen] = useState(true);
  const box = useRef<HTMLDivElement>(null);
  const frame = index === null ? last : (frames[index] ?? last);

  // It starts by itself, unless the visitor asked for less motion.
  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const timer = setTimeout(() => {
      setIndex(0);
      setMode("all");
    }, 1800);
    return () => clearTimeout(timer);
  }, []);

  // Nobody has to watch it, so it waits while it is off the screen.
  useEffect(() => {
    if (!box.current) return;
    const watcher = new IntersectionObserver(([entry]) => setSeen(entry?.isIntersecting ?? true));
    watcher.observe(box.current);
    return () => watcher.disconnect();
  }, []);

  const playing = mode === "all";
  useEffect(() => {
    if (index === null || mode === "still" || !seen) return;
    const next = index + 1;
    // A part that was picked by hand plays to its own end and stays there.
    if (mode === "part" && frames[next]?.step !== frames[index]?.step) return;
    const timer = setTimeout(() => setIndex(next % frames.length), frames[index]?.ms);
    return () => clearTimeout(timer);
  }, [index, mode, seen]);

  const toggle = () => {
    if (!playing) setIndex((i) => ((i ?? -1) + 1) % frames.length);
    setMode(playing ? "still" : "all");
  };

  return (
    <div ref={box}>
      <div className="picture">
        <Art name="land" className="land" />
        <div
          className={`scene ${index === null ? "" : "playing"} ${frame.hit ? "hit" : ""} ${seen && (index === null || mode !== "still") ? "" : "asleep"}`}
          data-step={frame.step}
          role="img"
          aria-label="A shop with one shirt left is copied onto three computers, and each writes a different fix. Fifteen buyers rush all three. One till sells the shirt twice. Take stock, then pay loses it in a crash. Hold, then confirm sells it once."
        >
          <div className="shop">
            <Art name="shop" />
            <b>1 left</b>
          </div>
          {flakes.map((style, i) => (
            <i key={i} className="fl" style={style} />
          ))}
          <p className="issue">
            <b>Bug report #1</b>
            15 sold. We had 1.
          </p>
          {fixes.map((fix, i) => (
            <Computer
              key={fix.name}
              at={i}
              look={frame.looks[i] ?? "calm"}
              said={frame.said[i] ?? ""}
              rush={frame.rush?.[i] ?? false}
              pair={frame.pair ?? false}
            />
          ))}
          <div className={`storm ${frame.storm ? "on" : ""}`}>
            <Art name="cloud" className="cl" />
            <Bolt side="b1" />
            <Bolt side="b2" />
          </div>
        </div>
      </div>
      <div className="page relative">
        <div className={`steps ${playing && seen ? "running" : ""}`} role="group" aria-label="The story, part by part">
          {steps.map(([name, text], i) => (
            <button
              key={name}
              type="button"
              aria-current={frame.step === i + 1 ? "step" : undefined}
              onClick={() => {
                setMode("part");
                setIndex(firstOf(i + 1));
              }}
              style={vars({ "--t": `${lengthOf(i + 1)}ms` })}
            >
              <i aria-hidden="true" />
              <b className="max-md:sr-only md:block">{name}</b>
              <span aria-hidden="true" className="font-bold md:hidden">
                {i + 1}
              </span>
              <span className="mt-0.5 block text-note text-dim max-md:sr-only">{text}</span>
            </button>
          ))}
          <button type="button" onClick={toggle} className="text-center! font-semibold" aria-label={playing ? "Pause the picture" : "Play the picture"}>
            {playing ? "Pause" : "Play"}
          </button>
        </div>
        <p className="mt-3 text-note text-dim">
          <span aria-hidden="true" className="font-bold text-paper md:hidden">
            {steps[frame.step - 1]?.[0]}.{" "}
          </span>
          The counts were measured in a rehearsal on one computer on December 30, 2026, with fixes prepared in advance.
        </p>
      </div>
    </div>
  );
}
