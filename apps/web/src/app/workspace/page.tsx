import type { Metadata } from "next";
import { Suspense } from "react";
import { Workspace } from "@/components/workspace";
import { OwnerGate } from "@/components/owner-gate";
import { Loading } from "@/components/states";

export const metadata: Metadata = {
  title: "Workspace",
  description: "Plan an experiment, approve it and start it.",
};

export default function Page() {
  return (
    <OwnerGate>
      <Suspense fallback={<Loading what="the page" />}>
        <Workspace />
      </Suspense>
    </OwnerGate>
  );
}
