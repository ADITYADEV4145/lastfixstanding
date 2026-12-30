"use client";

import { api } from "@/api/client";
import { useLoad } from "@/hooks/use-load";
import { experimentStateWords } from "@/lib/words";
import { Record, titleOf } from "./record/record";
import { RecordedBar } from "./recorded-bar";
import { Code, Loading, Nothing, Problem } from "./states";

export function Evidence() {
  const { data, error, reload } = useLoad("demo", api.demo);
  if (!data)
    return (
      <div className="mx-auto max-w-[84rem] px-4 py-10 sm:px-8">
        <h1 className="figure mb-6 text-[2.5rem]">Evidence</h1>
        {!error && <Loading what="the recorded run" />}
        {error?.status === 404 && (
          <Nothing title="No run has been published yet">
            <p>There is no evidence to show until the owner publishes a finished experiment.</p>
          </Nothing>
        )}
        {error && error.status !== 404 && <Problem error={error} retry={reload} />}
      </div>
    );
  return (
    <>
      <RecordedBar report={data} />
      <div className="mx-auto max-w-[84rem] px-4 pt-8 pb-20 sm:px-8">
        <p className="text-sm text-dim">{experimentStateWords[data.experiment.state]}</p>
        <h1 className="figure mt-1 mb-6 max-w-[24ch] text-[clamp(2rem,5vw,3rem)] sm:max-w-none">
          {titleOf(data.experiment)}
        </h1>
        <Record
          base="/evidence"
          view={data.experiment}
          comparison={data.comparison}
          events={data.events}
          receipts={data.connector_evidence ?? []}
          matches={data.memory_matches ?? []}
          owner={false}
        />
        <p className="mt-14 border-t border-rule pt-4 text-sm text-dim">
          Forkcast source commit <Code>{data.source_commit}</Code>. Experiment{" "}
          <Code>{data.experiment.spec.experiment_id}</Code>.
        </p>
      </div>
    </>
  );
}
