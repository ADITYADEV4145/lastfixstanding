"use client";

import { api } from "@/api/client";
import { useLoad } from "@/hooks/use-load";
import { NAME } from "@/lib/brand";
import { Record, RecordTitle } from "./record/record";
import { RunBar } from "./run-bar";
import { Code, Loading, Nothing, Problem } from "./states";

export function Evidence() {
  const { data, error, reload } = useLoad("demo", api.demo);
  if (!data)
    return (
      <div className="page py-10">
        <h1 className="figure mb-6 text-head-l">Evidence</h1>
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
      <RunBar view={data.experiment} recordedAt={data.recorded_at} />
      <div className="page pt-6 pb-20">
        <RecordTitle view={data.experiment} />
        <Record
          base="/evidence"
          view={data.experiment}
          comparison={data.comparison}
          events={data.events}
          patchTexts={data.patch_texts ?? []}
          owner={false}
        />
        <p className="mt-16 border-t border-rule pt-4 text-note text-dim">
          {NAME} source commit <Code>{data.source_commit}</Code>. Experiment{" "}
          <Code>{data.experiment.spec.experiment_id}</Code>.
        </p>
      </div>
    </>
  );
}
