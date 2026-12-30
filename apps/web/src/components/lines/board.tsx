"use client";

import type { ExperimentView } from "@/api/types";
import { useMedia } from "@/hooks/use-media";
import type { Run } from "@/lib/run";
import { Rows } from "./rows";
import type { PatchLink, TestLink } from "./parts";
import { Wide } from "./wide";

export const ROOM_FOR_DRAWING = "(min-width: 71.5rem)";
export const LOW_SCREEN = "(min-width: 64rem) and (max-height: 50rem)";

/** The drawing where there is room for it, and a row for each fork where there is not. */
export function Board({
  run,
  view,
  href,
  patch,
}: {
  run: Run;
  view: ExperimentView;
  href: TestLink;
  patch: PatchLink;
}) {
  const wide = useMedia(ROOM_FOR_DRAWING);
  const low = useMedia(LOW_SCREEN);
  return (
    <section aria-label="Every fork and every test">
      {wide ? <Wide run={run} view={view} href={href} patch={patch} low={low} /> : <Rows run={run} href={href} patch={patch} />}
    </section>
  );
}
