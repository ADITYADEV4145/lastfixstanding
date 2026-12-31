import { type ChildProcess, execFileSync, spawn } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { afterAll, beforeAll, expect, it } from "vitest";
import { createClient } from "@/api/client";
import { followEvents, type StreamSource, type StreamStatus } from "@/api/events";
import type { LastFixEvent } from "@/api/types";
import { parseDiff } from "@/lib/diff";

const web = fileURLToPath(new URL("../..", import.meta.url));
const root = join(web, "../..");
const port = 18765;
const base = `http://127.0.0.1:${port}`;
const scratch = mkdtempSync(join(tmpdir(), "lastfix-ui-"));

let server: ChildProcess;
let cookie = "";

const send: typeof fetch = async (input, init) => {
  const headers = new Headers(init?.headers);
  if (cookie) headers.set("cookie", cookie);
  const response = await fetch(input, { ...init, headers });
  const set = response.headers.get("set-cookie");
  if (set) cookie = /max-age=0/i.test(set) ? "" : (set.split(";")[0] ?? "");
  return response;
};
const api = createClient(send, base);

/** Just enough of EventSource for Node: it closes for good on any failure. */
class FetchSource implements StreamSource {
  readyState = 0;
  private listeners = new Map<string, (event: MessageEvent<string>) => void>();
  private controller = new AbortController();
  constructor(url: string) {
    void this.read(url).catch(() => this.fail());
  }
  addEventListener(type: string, listener: (event: MessageEvent<string>) => void) {
    this.listeners.set(type, listener);
  }
  close() {
    this.readyState = 2;
    this.controller.abort();
  }
  private fail() {
    if (this.readyState === 2) return;
    this.readyState = 2;
    this.fire("error");
  }
  private fire(type: string, data = "") {
    this.listeners.get(type)?.({ data } as MessageEvent<string>);
  }
  private async read(url: string) {
    const response = await fetch(url, { headers: { cookie }, signal: this.controller.signal });
    if (!response.ok || !response.body) return this.fail();
    this.readyState = 1;
    this.fire("open");
    let buffer = "";
    for await (const chunk of response.body.pipeThrough(new TextDecoderStream())) {
      buffer += chunk;
      const blocks = buffer.split("\n\n");
      buffer = blocks.pop() ?? "";
      for (const block of blocks) {
        const field = (name: string) =>
          block.split("\n").find((l) => l.startsWith(`${name}: `))?.slice(name.length + 2);
        const type = field("event");
        if (type && this.readyState === 1) this.fire(type, field("data") ?? "");
      }
    }
    this.fail();
  }
}

beforeAll(async () => {
  const samples = join(scratch, "samples.json");
  execFileSync("node", ["fixtures/export.ts", samples], { cwd: web });
  server = spawn(
    "uv",
    [
      "run", "python", "tests/e2e/ui_server.py", "--samples", samples, "--web", "apps/web/out",
      "--port", String(port), "--break-stream-at", "20",
    ],
    { cwd: root, stdio: "ignore", detached: true },
  );
  for (let i = 0; i < 100; i += 1) {
    if (await fetch(`${base}/health`).then((r) => r.ok, () => false)) return;
    await new Promise((done) => setTimeout(done, 200));
  }
  throw new Error("the sample server did not start");
});

afterAll(() => {
  if (server.pid) process.kill(-server.pid, "SIGTERM");
  rmSync(scratch, { recursive: true, force: true });
});

it("serves every page, its scripts and its styles under the real security policy", async () => {
  for (const path of ["/", "/evidence?tab=replay", "/workspace", "/experiment?id=x", "/memory", "/title"]) {
    const page = await fetch(base + path);
    expect(page.status, path).toBe(200);
    expect(page.headers.get("content-type")).toContain("text/html");
    expect(page.headers.get("content-security-policy")).toContain("default-src 'self'");
    const html = await page.text();
    const assets = [...html.matchAll(/(?:src|href)="(\/[^"]+\.(?:js|css|svg)[^"]*)"/g)].map((m) => m[1]);
    expect(assets.length).toBeGreaterThan(2);
    for (const asset of new Set(assets)) expect((await fetch(base + asset)).status, asset).toBe(200);
  }
  expect((await fetch(`${base}/nowhere`)).status).toBe(404);
});

it("gives a visitor the recorded run and refuses the rest", async () => {
  const demo = await api.demo();
  expect(demo.is_replay).toBe(true);
  expect(demo.experiment.spec.mode).toBe("fake");
  await expect(api.experiments()).rejects.toMatchObject({ status: 401 });
  await expect(api.signIn("not the passphrase")).rejects.toMatchObject({
    status: 401,
    message: "That passphrase is not right.",
  });
});

it("takes the owner from a bug to a downloaded patch, through a broken stream", async () => {
  expect((await api.signIn("sample passphrase")).owner).toBe(true);
  expect(await api.projects()).toEqual([]);
  const project = await api.createProject({
    repo_owner: "someone",
    repo_name: "shop",
    allowed_revision: "a".repeat(40),
  });
  const issue = await api.importIssue(project.project_id ?? "", 7);
  const planned = await api.plan({
    project_id: project.project_id ?? "",
    goal: "Never sell the last item twice.",
    issue_number: issue.number,
  });
  const id = planned.spec.experiment_id ?? "";
  expect(planned.state).toBe("approval_required");

  await expect(api.run(id, "too-early-key")).rejects.toMatchObject({ status: 409 });
  await expect(api.approve(id, "0".repeat(64))).rejects.toMatchObject({ code: "stale_plan" });
  const { spec_sha256 } = await api.digest(id);
  expect((await api.approve(id, spec_sha256)).state).toBe("approved");

  const events: LastFixEvent[] = [];
  const statuses: StreamStatus[] = [];
  const opened: string[] = [];
  const ended = new Promise<void>((done) => {
    followEvents({
      url: `${base}/api/experiments/${id}/events`,
      after: 0,
      open: (url) => {
        opened.push(url);
        return new FetchSource(url);
      },
      onEvents: (incoming) => events.push(...incoming),
      onStatus: (status) => {
        statuses.push(status);
        if (status === "ended") done();
      },
    });
  });
  await api.run(id, "one-key-per-tab");
  await api.run(id, "one-key-per-tab");
  await ended;

  expect(events.map((e) => e.seq)).toEqual(events.map((_, i) => i + 1));
  expect(events.length).toBeGreaterThan(20);
  expect(opened.length).toBeGreaterThan(1);
  expect(statuses).toContain("reconnecting");
  expect(opened.at(-1)).toMatch(/after=[1-9]\d*$/);

  const finished = await api.experiment(id);
  expect(finished.decision?.outcome).toBe("recommended");
  expect((await api.comparison(id)).results.length).toBeGreaterThan(0);
  const patch = finished.artifacts?.find((a) => a.kind === "patch");
  const body = await (await api.artifact(id, patch?.artifact_id ?? "")).text();
  expect(parseDiff(body)[0]?.path).toBe("demo/lastdrop/app/main.py");

  expect((await api.memory(project.project_id ?? "")).map((r) => r.verified)).toEqual([true]);
  expect((await api.export(id)).length).toBe(1);
  expect((await api.searchMemory(project.project_id ?? "", "two orders")).length).toBe(1);
  await api.signOut();
  await expect(api.experiment(id)).rejects.toMatchObject({ status: 401 });
});
