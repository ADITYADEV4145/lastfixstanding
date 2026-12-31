"use client";

import { api } from "@/api/client";
import type { TitleView } from "@/api/types";
import type { DemoReport } from "@/api/types";
import { type Loaded, useLoad } from "@/hooks/use-load";
import { boutHref, championHref, graveHref } from "@/lib/title";
import { Loading, Nothing, Problem } from "../states";
import { Belt } from "./belt";
import { Bouts } from "./bouts";
import { ChallengeForm } from "./challenge-form";
import { Graveyard } from "./graveyard";
import { RehearsalBar } from "./rehearsal";

function Intro({ holds }: { holds: boolean }) {
  return (
    <div className="page pt-10 pb-6">
      <h1 className="figure text-head-l">Defend the title</h1>
      <p className="mt-3 max-w-[68ch] text-lead">
        A shop has one item left. Many people click &ldquo;Buy&rdquo; at the same moment, and it sells the item to all of
        them. The fix that passes every test for this bug holds the title, until another one beats it.
      </p>
      {holds && (
        <p className="mt-2">
          <a href="#challenge" className="link link-alone">
            Challenge it with one sentence
          </a>
        </p>
      )}
    </div>
  );
}

function ChallengeSection() {
  return (
    <section id="challenge" aria-labelledby="challenge-title" className="page scroll-mt-12">
      <h2 id="challenge-title" className="figure text-head-l">
        Send in a challenger
      </h2>
      <p className="mt-3 max-w-[72ch]">
        You write one sentence. If the owner approves the fight, a coding agent turns it into a real fix, and the same
        tests run on your fix and on the champion.
      </p>
      <ChallengeForm />
    </section>
  );
}

export function TitleRecord({
  view,
  demo,
  children,
}: {
  view: TitleView;
  demo: Pick<Loaded<DemoReport>, "data" | "error">;
  children?: React.ReactNode;
}) {
  const known = demo.data !== null || demo.error?.status === 404;
  const missing = known
    ? "The full record of this run is not published."
    : demo.error && "The record of this run could not be looked up.";
  return (
    <>
      <RehearsalBar view={view} />
      <Intro holds={view.champion !== null} />
      <div className="space-y-24 pb-24">
        <Belt champion={view.champion} evidence={view.champion && championHref(view.champion, demo.data)} />
        <Graveyard
          graves={view.graves}
          evidence={(grave) => ({ href: graveHref(grave, demo.data), missing: missing || null })}
        />
        {children}
        <Bouts bouts={view.bouts} evidence={(bout) => boutHref(bout, demo.data)} />
      </div>
    </>
  );
}

export function Title() {
  const { data, error, reload } = useLoad("title", api.title);
  const demo = useLoad(data && "demo", api.demo);
  if (data)
    return (
      <TitleRecord view={data} demo={demo}>
        <ChallengeSection />
      </TitleRecord>
    );
  return (
    <>
      <Intro holds={false} />
      <div className="page pb-20">
        {!error && (
          <div className="min-h-screen">
            <Loading what="the champion" />
          </div>
        )}
        {error?.code === "no_title" && (
          <Nothing title="No champion has been published yet">
            <p>
              When the owner publishes the title, its champion, its bouts and the fixes that broke appear here. You can
              already send in a challenger.
            </p>
          </Nothing>
        )}
        {error && error.code !== "no_title" && <Problem error={error} retry={reload} />}
      </div>
      {error && (
        <div className="pb-24">
          <ChallengeSection />
        </div>
      )}
    </>
  );
}
