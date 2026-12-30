import type { Metadata } from "next";
import { Suspense } from "react";
import { Experiment } from "@/components/experiment";
import { OwnerGate } from "@/components/owner-gate";
import { Loading } from "@/components/states";

export const metadata: Metadata = {
  title: "Experiment",
  description: "One experiment, live, with everything it has recorded so far.",
};

export default function Page() {
  return (
    <OwnerGate>
      <Suspense fallback={<Loading what="the page" />}>
        <Experiment />
      </Suspense>
    </OwnerGate>
  );
}
