"use client";

import type { StreamSource } from "../src/api/events";
import type { Capability, ExperimentView } from "../src/api/types";
import type { Challenge, ChallengeCreate, TitleView } from "../src/api/types";
import { records, type SampleName, samples, SENTINEL, toDemo } from "./build";
import { challenges, INVITE, titles } from "./title";

const names = [...Object.keys(samples), "empty", "error", "offline"] as const;
type Choice = SampleName | "empty" | "error" | "offline";

function choice(): Choice {
  const key = "lastfix-sample";
  const asked = new URLSearchParams(location.search).get("sample");
  if (asked && (names as readonly string[]).includes(asked)) sessionStorage.setItem(key, asked);
  return (sessionStorage.getItem(key) as Choice | null) ?? "win";
}

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
const refuse = (code: string, message: string, status: number) => json({ code, message }, status);

let owner = true;
const changes = new Map<string, Partial<ExperimentView>>();
const viewOf = (name: SampleName): ExperimentView => {
  const { view } = samples[name];
  return { ...view, ...changes.get(view.spec.experiment_id ?? "") };
};

const titleFor: Partial<Record<Choice, TitleView>> = {
  "no-winner": titles.vacant,
  single: titles.fresh,
  mixed: titles.mixed,
};
let queue: Challenge[] = challenges;

const states: [Capability["name"], Capability["state"]][] = [
  ["sprites", "not_configured"],
  ["github", "connected"],
  ["model", "tested"],
  ["box", "tested"],
  ["pinecone", "restricted"],
  ["deepgram", "not_configured"],
  ["workos", "failed"],
];

const project = {
  project_id: "prj_sample0000000001",
  owner_id: "owner",
  repo_owner: "sample-owner",
  repo_name: "sample-shop",
  allowed_revision: samples.win.view.spec.base_commit,
  adapter: "lastdrop-http-v1",
  connector_identity: null,
  created_at: samples.win.view.spec.created_at,
};

export const send: typeof fetch = async (input, init) => {
  const url = new URL(String(input), location.origin);
  const method = init?.method ?? "GET";
  const pick = choice();
  await new Promise((done) => setTimeout(done, 120));
  if (pick === "offline") throw new TypeError("Failed to fetch");
  if (pick === "error") return refuse("internal_error", "Something went wrong on the server.", 500);
  const path = url.pathname;
  if (path === "/api/session") {
    if (method === "POST") {
      const { passphrase } = JSON.parse(String(init?.body)) as { passphrase: string };
      owner = passphrase !== "wrong passphrase";
      if (!owner) return refuse("unauthorized", "That passphrase is not right.", 401);
    } else if (method === "DELETE") owner = false;
    return json({ owner });
  }
  if (path === "/api/demo/latest")
    return pick === "empty"
      ? refuse("no_demo", "No finished experiment has been published yet.", 404)
      : json(toDemo(samples[pick]));
  if (path === "/api/capabilities")
    return json({
      schema_version: "1.1.0",
      mode: "fake",
      owner_authenticated: owner,
      can_execute: owner,
      items: states.map(([name, state]) => ({ name, state, detail: `Sample detail (${SENTINEL}).` })),
    });
  if (path === "/api/projects")
    return method === "POST" ? json(project, 201) : json(pick === "empty" ? [] : [project]);
  if (path.startsWith("/api/title"))
    return pick === "empty"
      ? refuse("no_title", "No title has been published yet.", 404)
      : json(titleFor[pick] ?? titles.full);
  if (path === "/api/challenges") {
    if (method !== "POST") return json(pick === "empty" ? [] : queue);
    const body = JSON.parse(String(init?.body)) as ChallengeCreate;
    if (body.invite === "sample-closed") return refuse("challenges_closed", "No invite code is configured.", 404);
    if (body.invite === "sample-full") return refuse("challenges_full", "The daily limit is reached.", 429);
    if (body.invite !== INVITE) return refuse("invite", "Wrong code.", 403);
    const added: Challenge = {
      challenge_id: `chl_sample_${queue.length}`,
      text: body.text,
      name: body.name ?? null,
      at: new Date().toISOString(),
      state: "waiting",
      experiment_id: null,
    };
    queue = [added, ...queue];
    return json(added, 201);
  }
  const asked = /^\/api\/challenges\/([^/]+)\/(plan|decline)$/.exec(path);
  if (asked?.[2] === "plan") return json(viewOf("approval"), 201);
  if (asked) {
    queue = queue.map((c) => (c.challenge_id === asked[1] ? { ...c, state: "declined" } : c));
    return json(queue.find((c) => c.challenge_id === asked[1]));
  }
  if (path.endsWith("/issue-import")) return json(samples.win.view.spec.issue);
  if (path === "/api/experiments/plan") return json(viewOf("approval"), 201);
  if (path === "/api/experiments")
    return json(pick === "empty" ? [] : (Object.keys(samples) as SampleName[]).map(viewOf));
  if (path === "/api/memory/search")
    return json(
      (url.searchParams.get("q") ?? "").includes("nothing")
        ? []
        : samples.win.view.memory_matches,
    );
  if (path === "/api/memory") return json(pick === "empty" ? [] : records);
  const match = /^\/api\/experiments\/([^/]+)(?:\/(\w+))?(?:\/([^/]+))?$/.exec(path);
  const name = (Object.keys(samples) as SampleName[]).find(
    (n) => samples[n].view.spec.experiment_id === match?.[1],
  );
  if (!match?.[1] || !name) return refuse("not_found", "There is no such experiment.", 404);
  const change = (next: Partial<ExperimentView>) => {
    changes.set(match[1] ?? "", { ...changes.get(match[1] ?? ""), ...next });
    return json(viewOf(name));
  };
  switch (match[2]) {
    case undefined:
      return json(viewOf(name));
    case "comparison":
      return json(samples[name].comparison);
    case "digest":
      return json({ experiment_id: match[1], spec_sha256: "5a".repeat(32) });
    case "approve":
      return change({ state: "approved" });
    case "run":
      return change({ state: "preparing" });
    case "cancel":
      return change({ cancel_requested: true });
    case "export":
      return json(samples[name].view.connector_evidence);
    case "artifacts": {
      const text = samples[name].patches[match[3] ?? ""];
      return text ? new Response(text) : refuse("not_found", "There is no such file.", 404);
    }
    default:
      return refuse("not_found", "No such route.", 404);
  }
};

export function openSource(url: string): StreamSource {
  const id = /experiments\/([^/]+)/.exec(url)?.[1];
  const after = Number(new URL(url, location.origin).searchParams.get("after"));
  const sample = Object.values(samples).find((s) => s.view.spec.experiment_id === id);
  const listeners = new Map<string, (event: MessageEvent<string>) => void>();
  const source: StreamSource = {
    readyState: 0,
    addEventListener: (type, listener) => listeners.set(type, listener),
    close: () => {
      source.readyState = 2;
    },
  };
  const fire = (type: string, data = "") => {
    if (source.readyState !== 2) listeners.get(type)?.(new MessageEvent(type, { data }));
  };
  setTimeout(() => {
    fire("open");
    for (const event of sample?.events ?? [])
      if (event.seq > after) fire("lastfix", JSON.stringify(event));
    if (sample?.view.decision || sample?.view.state === "failed" || sample?.view.state === "cancelled")
      fire("end", "{}");
  }, 60);
  return source;
}

export function SampleBanner() {
  return (
    <details className="group bg-hold px-4 text-sm text-ink sm:px-8">
      <summary className="mx-auto flex min-h-8 max-w-[84rem] items-center [&::before]:border-ink">
        <span>
          <strong>Sample data.</strong> Every number, name and result here is invented.
        </span>
      </summary>
      <p className="mx-auto max-w-[84rem] pb-2">
        Show{" "}
        {names.map((name) => (
          <a key={name} href={`?sample=${name}`} className="mr-3 inline-block py-1 underline">
            {name}
          </a>
        ))}
      </p>
    </details>
  );
}
