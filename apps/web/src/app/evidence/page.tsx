import type { Metadata } from "next";
import { Suspense } from "react";
import { Evidence } from "@/components/evidence";
import { Loading } from "@/components/states";

export const metadata: Metadata = {
  title: "Evidence",
  description: "Every test, every fork, the patches and the full log of the recorded run.",
};

export default function Page() {
  return (
    <Suspense
      fallback={
        <div className="mx-auto max-w-[84rem] px-4 py-10 sm:px-8">
          <Loading what="the recorded run" />
        </div>
      }
    >
      <Evidence />
    </Suspense>
  );
}
