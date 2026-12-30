"use client";

import { useState } from "react";
import { api, artifactPath } from "@/api/client";
import type { ArtifactRef, PatchArtifact } from "@/api/types";
import { useLoad } from "@/hooks/use-load";
import { type DiffFile, parseDiff } from "@/lib/diff";
import { formatBytes, plural } from "@/lib/format";
import type { Lane } from "@/lib/lanes";
import { LaneTag, VerdictGlyph } from "../glyphs";
import { Code, Loading, Nothing, Problem } from "../states";

const looks = {
  add: { row: "bg-[#14301f]", sign: "+", word: "added" },
  remove: { row: "bg-[#38191b]", sign: "-", word: "removed" },
  context: { row: "", sign: " ", word: "" },
  note: { row: "text-dim", sign: "\\", word: "" },
};

export function Diff({ files }: { files: DiffFile[] }) {
  return (
    <div className="space-y-6">
      {files.map((file) => (
        <section key={file.path} aria-label={file.path} className="min-w-0 border border-rule">
          <h4 className="flex flex-wrap items-baseline justify-between gap-x-4 bg-panel px-3 py-2">
            <Code>{file.path}</Code>
            <span className="text-sm text-dim">
              {file.added} added, {file.removed} removed
            </span>
          </h4>
          <div
            tabIndex={0}
            role="region"
            aria-label={`Changes in ${file.path}`}
            className="overflow-x-auto"
          >
            <table className="min-w-full border-collapse font-mono text-[0.8125rem] leading-[1.55]">
              {file.hunks.map((hunk, h) => (
                <tbody key={h}>
                  <tr>
                    <td colSpan={4} className="border-t border-rule px-3 py-1 whitespace-pre text-dim">
                      {hunk.header}
                    </td>
                  </tr>
                  {hunk.lines.map((line, i) => (
                    <tr key={i} className={looks[line.kind].row}>
                      <td className="hidden w-px px-2 text-right text-dim select-none sm:table-cell">
                        {line.before}
                      </td>
                      <td className="w-px px-2 text-right text-dim select-none">
                        {line.after ?? <span className="sm:hidden">{line.before}</span>}
                      </td>
                      <td className="w-px pl-1 select-none">
                        <span aria-hidden="true">{looks[line.kind].sign}</span>
                        <span className="sr-only">{looks[line.kind].word}</span>
                      </td>
                      <td className="pr-4 pl-2 whitespace-pre">{line.text}</td>
                    </tr>
                  ))}
                </tbody>
              ))}
            </table>
          </div>
        </section>
      ))}
    </div>
  );
}

const artifactFor = (patch: PatchArtifact, artifacts: ArtifactRef[]) =>
  artifacts.find((a) => a.kind === "patch" && a.sha256 === patch.sha256) ?? null;

function PatchText({ experimentId, artifact }: { experimentId: string; artifact: ArtifactRef }) {
  const { data, error, loading, reload } = useLoad(
    `${experimentId}/${artifact.artifact_id}`,
    async (signal) => (await api.artifact(experimentId, artifact.artifact_id, signal)).text(),
  );
  if (loading) return <Loading what="the patch" />;
  if (error) return <Problem error={error} retry={reload} />;
  const files = parseDiff(data ?? "");
  if (files.length === 0)
    return data ? (
      <pre
        tabIndex={0}
        role="region"
        aria-label="Patch text"
        className="overflow-x-auto border border-rule p-3 font-mono text-[0.8125rem]"
      >
        {data}
      </pre>
    ) : (
      <Nothing title="The patch file is empty" />
    );
  return <Diff files={files} />;
}

export function PatchViewer({
  lanes,
  artifacts,
  experimentId,
  owner,
}: {
  lanes: Lane[];
  artifacts: ArtifactRef[];
  experimentId: string;
  owner: boolean;
}) {
  const fixes = lanes.filter((l) => l.id !== "control");
  const [wanted, setWanted] = useState<string | null>(null);
  const lane = fixes.find((l) => l.id === wanted) ?? fixes.find((l) => l.patch) ?? fixes[0];
  if (!lane) return null;
  const artifact = lane.patch ? artifactFor(lane.patch, artifacts) : null;
  return (
    <>
      {fixes.length > 1 && (
        <div role="group" aria-label="Patch to show" className="mb-5 flex flex-wrap gap-2">
          {fixes.map((l) => (
            <button
              key={l.id}
              type="button"
              aria-pressed={l.id === lane.id}
              onClick={() => setWanted(l.id)}
              className="button text-left aria-pressed:border-paper aria-pressed:bg-raise"
            >
              <LaneTag tag={l.tag} tone={l.tone} small />
              {l.title}
            </button>
          ))}
        </div>
      )}
      {!lane.patch ? (
        <Nothing title="No patch was collected for this fix">
          {lane.worker?.error && <p>{lane.worker.error}</p>}
        </Nothing>
      ) : (
        <div className="space-y-4">
          <div className="text-sm">
            <p>
              {lane.author}. {lane.patch.lines_added} added, {lane.patch.lines_removed} removed in{" "}
              {plural(lane.patch.changed_paths.length, "file")}, {formatBytes(lane.patch.size_bytes)}.
            </p>
            <p className="mt-1 text-dim">
              SHA-256 <Code>{lane.patch.sha256}</Code>
            </p>
            {lane.patch.validation && (
              <p className="mt-2 flex items-start gap-2">
                <span className="mt-1">
                  <VerdictGlyph verdict={lane.patch.validation.accepted ? "pass" : "fail"} />
                </span>
                {lane.patch.validation.accepted
                  ? "Only touched files the plan allowed."
                  : `Refused before testing: ${(lane.patch.validation.reasons ?? []).join(" ")}`}
              </p>
            )}
          </div>
          {owner && artifact && (
            <>
              <a
                className="button"
                href={artifactPath(experimentId, artifact.artifact_id)}
                download={artifact.filename}
              >
                Download {artifact.filename}
              </a>
              <PatchText key={artifact.artifact_id} experimentId={experimentId} artifact={artifact} />
            </>
          )}
          {owner && !artifact && (
            <Nothing title="The patch file is not in the artifact store">
              <p>Only its record is left, shown above.</p>
            </Nothing>
          )}
          {!owner && (
            <div>
              <ul className="border-t border-rule">
                {lane.patch.changed_paths.map((path) => (
                  <li key={path} className="border-b border-rule py-2">
                    <Code>{path}</Code>
                  </li>
                ))}
              </ul>
              <p className="mt-3 max-w-[68ch] text-sm text-dim">
                The public copy of a run holds the record of each patch, not its text. The
                fingerprint above identifies the exact file that was tested.
              </p>
            </div>
          )}
        </div>
      )}
    </>
  );
}
