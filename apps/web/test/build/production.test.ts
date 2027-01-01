import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { beforeAll, describe, expect, it } from "vitest";
import { samples, SENTINEL } from "../../fixtures/build";
import { challenges, INVITE, titles } from "../../fixtures/title";
import { SOURCE } from "../../src/lib/brand";

const out = fileURLToPath(new URL("../../out", import.meta.url));
const files: { path: string; body: string }[] = [];

beforeAll(() => {
  const walk = (folder: string) => {
    for (const name of readdirSync(folder)) {
      const path = join(folder, name);
      if (statSync(path).isDirectory()) walk(path);
      else files.push({ path: path.slice(out.length), body: readFileSync(path, "latin1") });
    }
  };
  walk(out);
});

const holding = (needle: string | RegExp) =>
  files
    .filter((f) => (typeof needle === "string" ? f.body.includes(needle) : needle.test(f.body)))
    .map((f) => f.path);

describe("the production build", () => {
  it("has every page as a plain file", () => {
    for (const page of ["index", "evidence", "workspace", "experiment", "memory", "title", "404"])
      expect(files.map((f) => f.path)).toContain(`/${page}.html`);
  });

  it("holds no sample data", () => {
    const needles = [
      SENTINEL,
      "exp_sample",
      "sample-checkpoint",
      "Sample data",
      "sample-owner",
      ...Object.values(samples).flatMap((s) => s.view.spec.hypotheses.map((h) => h.title)),
      INVITE,
      ...challenges.map((c) => c.text),
      ...Object.values(titles).flatMap((t) => [...t.graves, ...(t.champion ? [t.champion] : [])].map((g) => g.title)),
    ];
    for (const needle of needles) expect(holding(needle), needle).toEqual([]);
  });

  it("would notice sample data, had there been any", () => {
    expect(holding("What buyers were told").length).toBeGreaterThan(0);
  });

  it("loads nothing from another host", () => {
    // A link that the visitor has to press loads nothing by itself. The one to the source code is the only one.
    const source = new RegExp(`<a href="${SOURCE}"`, "g");
    const outside = files.flatMap((f) =>
      [...f.body.replace(source, "<a").matchAll(/(?:src|href)="(https?:)?\/\/[^"]+"|url\(["']?(?:https?:)?\/\/[^)]+\)/g)].map(
        (m) => `${f.path}: ${m[0]}`,
      ),
    );
    expect(outside).toEqual([]);
    expect(holding(/url\(["']?data:(font|application)/)).toEqual([]);
  });

  it("ships the fonts it names", () => {
    const fonts = files.filter((f) => f.path.endsWith(".woff2"));
    expect(fonts.length).toBeGreaterThanOrEqual(4);
  });
});
