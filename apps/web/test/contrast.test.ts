import { readFileSync } from "node:fs";
import { expect, it } from "vitest";

const css = readFileSync(new URL("../src/app/globals.css", import.meta.url), "utf8");
const token = (name: string) => {
  const value = new RegExp(`--color-${name}: (#[0-9a-f]{6})`).exec(css)?.[1];
  if (!value) throw new Error(`no colour named ${name}`);
  return value;
};

const luminance = (hex: string) => {
  const [r = 0, g = 0, b = 0] = [1, 3, 5].map((i) => {
    const c = Number.parseInt(hex.slice(i, i + 2), 16) / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};
const ratio = (a: string, b: string) => {
  const [low = 0, high = 0] = [luminance(a), luminance(b)].sort((x, y) => x - y);
  return (high + 0.05) / (low + 0.05);
};

const surfaces = ["ink", "panel", "raise", "fail-deep"];

it.each(surfaces)("text reads on %s", (surface) => {
  for (const text of ["paper", "dim"])
    expect(ratio(token(text), token(surface)), text).toBeGreaterThanOrEqual(4.5);
});

it.each(["added", "removed"])("code reads on lines that were %s", (surface) => {
  for (const text of ["paper", "dim"]) expect(ratio(token(text), token(surface))).toBeGreaterThanOrEqual(4.5);
});

it("the rehearsal label reads on the strip", () => {
  expect(ratio(token("hold"), token("raise"))).toBeGreaterThanOrEqual(4.5);
});

it("dark text reads on light surfaces", () => {
  for (const surface of ["paper", "hold"])
    expect(ratio(token("ink"), token(surface))).toBeGreaterThanOrEqual(4.5);
});

it.each(["ink", "panel", "raise"])("marks and control borders stand out from %s", (surface) => {
  for (const mark of ["edge", "slate", "blue", "violet", "rose", "pass", "hold", "fail"])
    expect(ratio(token(mark), token(surface)), mark).toBeGreaterThanOrEqual(3);
});

it("the oversold figure reads on its own background", () => {
  expect(ratio(token("fail"), token("fail-deep"))).toBeGreaterThanOrEqual(4.5);
});
