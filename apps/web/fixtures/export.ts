import { writeFileSync } from "node:fs";
import { samples, toDemo } from "./build.ts";

const target = process.argv[2];
if (!target) throw new Error("usage: node fixtures/export.ts <file.json>");
writeFileSync(
  target,
  JSON.stringify(
    Object.fromEntries(
      Object.entries(samples).map(([name, sample]) => [
        name,
        { demo: toDemo(sample), patches: sample.patches },
      ]),
    ),
  ),
);
