import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { ApiError, createClient } from "@/api/client";
import type { Bout, Grave } from "@/api/types";
import type { CaseOrigin, InvariantId } from "@/api/types";
import { ChallengeList } from "@/components/challenges";
import { ChallengeForm, problemWith, Queued } from "@/components/title/challenge-form";
import { TitleRecord } from "@/components/title/title";
import { boutStory, epitaphOf, graveHref } from "@/lib/title";
import { invariantWords } from "@/lib/words";
import { samples, toDemo } from "../fixtures/build";
import { challenges, titles } from "../fixtures/title";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: () => {} }), usePathname: () => "/title" }));

const text = (html: string) => html.replace(/<[^>]+>/g, " ").replace(/&#x27;/g, "'").replace(/\s+/g, " ");
const demo = toDemo(samples.win);
const show = (name: keyof typeof titles, data: typeof demo | null = demo) =>
  renderToStaticMarkup(<TitleRecord view={titles[name]} demo={{ data, error: data ? null : new ApiError(404, "no_demo", "") }} />);
const [crashed, planned] = titles.full.graves as [Grave, Grave];

describe("the epitaph", () => {
  it("tells what the record tells", () => {
    expect(epitaphOf(crashed)).toBe(
      "Passed 7 of 7 planned tests. Then the shop crashed during a payment. Its stock and its orders told different stories.",
    );
    expect(epitaphOf(planned)).toBe(
      "Passed 6 of 7 planned tests. The death certificate says \u201cTwenty buyers, one item, two processes\u201d. It sold what it did not have.",
    );
    expect(epitaphOf({ ...planned, passed_planned: 0 })).toMatch(/^Passed none of 7 planned tests\./);
    expect(epitaphOf({ ...planned, planned: 0, passed_planned: 0 })).toMatch(/^No planned tests are on its record\./);
  });

  it("speaks of a crash only when the test had one", () => {
    const plain = { ...crashed, case_title: "A large crowd and more demand than stock" };
    expect(epitaphOf(plain)).toContain("Then came a test that was not in the plan.");
    expect(epitaphOf({ ...plain, origin: "memory" })).toContain("Then an old failure came back.");
    expect(epitaphOf({ ...plain, origin: "heldout" })).toContain("Then came the final exam.");
  });

  it("has words for every rule and every origin", () => {
    for (const invariant of Object.keys(invariantWords) as InvariantId[])
      for (const origin of ["fixed", "generated", "memory", "heldout"] satisfies CaseOrigin[])
        expect(epitaphOf({ ...crashed, invariant, origin })).not.toMatch(/undefined|\u2014/);
  });
});

describe("a bout", () => {
  const story = (part: Partial<Bout>) =>
    boutStory({ ...(titles.full.bouts[0] as Bout), champion_before: "Old", champion_after: "Old", challenger: "New", ...part });
  it("is told from its outcome and its names", () => {
    expect(story({ outcome: "defended" })).toBe("\u201cOld\u201d kept the title against \u201cNew\u201d.");
    expect(story({ outcome: "dethroned", champion_after: "New" })).toBe("\u201cNew\u201d took the title from \u201cOld\u201d.");
    expect(story({ outcome: "crowned", champion_before: null })).toBe("\u201cOld\u201d took the empty title.");
    expect(story({ outcome: "undecided" })).toBe("Nobody won. \u201cOld\u201d stays champion.");
    expect(story({ outcome: "undecided", champion_before: null, champion_after: null })).toBe("Nobody won. The title stays empty.");
  });
  it("says so when the champion fell without a successor, whatever the outcome is called", () => {
    for (const outcome of ["undecided", "dethroned"] as const)
      expect(story({ outcome, champion_after: null })).toBe("\u201cOld\u201d lost the title, and nobody took it.");
  });
});

describe("the page", () => {
  it("shows the champion, its defences and the graves", () => {
    const page = text(show("full"));
    expect(page).toContain("Reserve with a time limit");
    expect(page).toContain("2 title defences");
    expect(page).toContain("Take the stock in one statement");
  });

  it("links to evidence only when that run is the published one and holds the test", () => {
    expect(graveHref(crashed, demo)).toBe("/evidence?tab=replay&case=probe-d0e92d3f");
    expect(graveHref(planned, demo)).toBeNull();
    expect(graveHref({ ...crashed, case_id: "gone" }, demo)).toBeNull();
    expect(graveHref(crashed, null)).toBeNull();
    expect(show("full").match(/See the evidence/g)).toHaveLength(1);
    expect(show("full", null)).not.toContain('href="/evidence');
    expect(text(show("full", null))).toContain("The full record of this run is not published.");
  });

  it("does not call a record unpublished when it could not be looked up", () => {
    const html = renderToStaticMarkup(
      <TitleRecord view={titles.full} demo={{ data: null, error: new ApiError(500, "internal_error", "") }} />,
    );
    expect(html).not.toContain("not published");
    expect(html).toContain("could not be looked up");
  });

  it("labels rehearsals, and only those", () => {
    const { champion, bouts, graves } = titles.full;
    const count = (html: string) => text(html).match(/\bRehearsal\b(?!:)/g)?.length ?? 0;
    expect(count(show("full"))).toBe(1 + bouts.length + graves.length);
    expect(text(show("mixed"))).toContain("Some of these were rehearsals");
    const real = <T extends { rehearsal: boolean }>(entry: T) => ({ ...entry, rehearsal: false, title: "A", champion_before: "A", champion_after: "A", challenger: "B" });
    const html = renderToStaticMarkup(
      <TitleRecord
        view={{ champion: champion && real(champion), bouts: bouts.map(real), graves: graves.map(real) }}
        demo={{ data: null, error: null }}
      />,
    );
    expect(html).not.toMatch(/rehearsal/i);
  });

  it("is complete in every state", () => {
    expect(text(show("vacant"))).toContain("The title is vacant");
    expect(text(show("fresh"))).toContain("No title defence yet");
    for (const name of Object.keys(titles) as (keyof typeof titles)[]) {
      const html = show(name);
      expect(text(html)).not.toMatch(/\u2014|undefined|null|NaN|\[object/);
      const ids = [...html.matchAll(/ id="([^"]+)"/g)].map((m) => m[1]);
      for (const [, id] of html.matchAll(/aria-labelledby="([^"]+)"/g)) expect(ids).toContain(id);
    }
  });
});

describe("a challenge", () => {
  it("says before and after sending that it waits for the owner", () => {
    expect(text(renderToStaticMarkup(<ChallengeForm />))).toContain("Your challenge waits until the owner approves the fight.");
    const [, second] = challenges;
    if (!second) throw new Error("no sample challenge");
    const html = renderToStaticMarkup(<Queued challenge={second} onAgain={() => {}} />);
    expect(html).toContain("&lt;b&gt;Sample markup&lt;/b&gt;");
    expect(text(html)).toContain("Nothing has run.");
  });

  it("explains every refusal in its own words", () => {
    const said = ["invite", "challenges_closed", "challenges_full", "offline"].map((code) =>
      problemWith(new ApiError(code === "offline" ? 0 : 400, code, "raw")),
    );
    expect(new Set(said).size).toBe(4);
    expect(said).not.toContain("raw");
    expect(problemWith(new ApiError(422, "invalid_request", "These fields are not valid: body.text"))).toContain("body.text");
  });

  it("lists only what waits, as text", () => {
    const html = renderToStaticMarkup(<ChallengeList challenges={challenges} projects={[]} />);
    expect(html.match(/Plan this fight/g)).toHaveLength(2);
    expect(html).toContain("&lt;b&gt;");
    expect(html).toContain("Add a project");
    expect(html).not.toContain("planned long ago");
  });

  it("goes to the agreed addresses with the agreed bodies", async () => {
    const calls: [string, string, string | null, unknown][] = [];
    const api = createClient(async (input, init) => {
      const headers = new Headers(init?.headers);
      calls.push([init?.method ?? "", String(input), headers.get("x-lastfix-request"), init?.body && JSON.parse(String(init.body))]);
      return Response.json({});
    });
    await api.title();
    await api.challenge({ text: "x".repeat(20), invite: "sample-invite" });
    await api.declineChallenge("a/b");
    await api.planFight("c", { project_id: "p", budget: {} as never });
    expect(calls).toEqual([
      ["GET", "/api/title", null, undefined],
      ["POST", "/api/challenges", "1", { text: "x".repeat(20), invite: "sample-invite" }],
      ["POST", "/api/challenges/a%2Fb/decline", "1", undefined],
      ["POST", "/api/challenges/c/plan", "1", { project_id: "p", budget: {} }],
    ]);
  });
});
