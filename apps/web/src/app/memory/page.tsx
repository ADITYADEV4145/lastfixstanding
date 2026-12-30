import type { Metadata } from "next";
import { Suspense } from "react";
import { Memory } from "@/components/memory";
import { OwnerGate } from "@/components/owner-gate";
import { Loading } from "@/components/states";

export const metadata: Metadata = {
  title: "Failure memory",
  description: "Failures the evaluator has confirmed, kept for later experiments.",
};

export default function Page() {
  return (
    <OwnerGate>
      <Suspense fallback={<Loading what="the page" />}>
        <Memory />
      </Suspense>
    </OwnerGate>
  );
}
