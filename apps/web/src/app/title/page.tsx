import type { Metadata } from "next";
import { Title } from "@/components/title/title";

export const metadata: Metadata = {
  title: "Defend the title",
  description: "The reigning fix, every fix it outlived, and a way to challenge it with one sentence.",
};

export default function Page() {
  return <Title />;
}
