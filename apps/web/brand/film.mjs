// Films the moving picture for the README, from the built pages: CHROMIUM_PATH=... node brand/film.mjs (needs ffmpeg)
import { execFileSync } from "node:child_process";
import { createServer } from "node:http";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { extname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "@playwright/test";

const file = (path) => fileURLToPath(new URL(path, import.meta.url));
const types = { ".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".svg": "image/svg+xml" };
const server = createServer((request, response) => {
  const path = new URL(request.url, "http://x").pathname;
  try {
    const body = readFileSync(join(file("../out"), path === "/" ? "index.html" : path));
    response.writeHead(200, { "content-type": types[extname(path || ".html")] ?? (path === "/" ? "text/html" : "application/octet-stream") });
    response.end(body);
  } catch {
    response.writeHead(404).end();
  }
}).listen(0, "127.0.0.1");
await new Promise((done) => server.once("listening", done));

const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH, args: ["--no-sandbox"] });
const home = `http://127.0.0.1:${server.address().port}/`;
const still = await browser.newPage({ viewport: { width: 1380, height: 1300 }, reducedMotion: "reduce" });
await still.goto(home);
await still.evaluate(() => document.fonts.ready);
await still.locator("#break").scrollIntoViewIfNeeded();
await still.waitForTimeout(1500);
await still.addStyleTag({ content: "#break { padding-block: 32px }" });
await still.locator("#break").screenshot({ path: file("../../../docs/images/break-it.png") });
await still.close();

const size = { width: 1180, height: 770 };
const page = await browser.newPage({ viewport: size });
await page.goto(home);
// Only the headline, the picture and its steps. Snow would make the file several times as large.
await page.addStyleTag({
  content: `header, .hero + p, .hero + p + p, .fl, .steps + p { display: none !important }
    .scene { --u: calc(100cqw / 1280) !important } .hero { margin-bottom: 24px } .steps { grid-template-columns: repeat(5, 1fr) !important } .steps button:last-child { display: none }`,
});
await page.evaluate(() => document.fonts.ready);
const shots = mkdtempSync(join(tmpdir(), "film-"));
const frames = [];
const cast = await page.context().newCDPSession(page);
cast.on("Page.screencastFrame", ({ data, metadata, sessionId }) => {
  const name = `${String(frames.length).padStart(5, "0")}.png`;
  writeFileSync(join(shots, name), Buffer.from(data, "base64"));
  frames.push({ name, at: metadata.timestamp });
  // The last one can arrive after the browser has closed.
  cast.send("Page.screencastFrameAck", { sessionId }).catch(() => {});
});
await page.locator('.scene[data-step="1"]').waitFor();
await cast.send("Page.startScreencast", { format: "png", everyNthFrame: 1 });
await page.waitForTimeout(17_000);
await cast.send("Page.stopScreencast");
await browser.close();
server.close();

const list = frames
  .map((f, i) => `file '${f.name}'\nduration ${Math.max(0.001, (frames[i + 1]?.at ?? f.at + 0.1) - f.at).toFixed(4)}`)
  .join("\n");
writeFileSync(join(shots, "list.txt"), list);
execFileSync("ffmpeg", [
  "-loglevel", "error", "-y", "-f", "concat", "-i", join(shots, "list.txt"),
  "-vf", "fps=12,scale=900:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=160:stats_mode=full[p];[b][p]paletteuse=dither=none:diff_mode=rectangle",
  "-loop", "0", file("../../../docs/images/film.gif"),
]);
rmSync(shots, { recursive: true });
console.log(`${frames.length} frames`);
