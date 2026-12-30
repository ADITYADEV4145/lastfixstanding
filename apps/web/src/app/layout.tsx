import type { Metadata, Viewport } from "next";
import { SampleBanner } from "#transport";
import { Header } from "@/components/header";
import "./globals.css";

export const metadata: Metadata = {
  title: { default: "Forkcast", template: "%s | Forkcast" },
  description:
    "Forks one saved computer for every possible fix, attacks each fix with the same workload, and keeps the evidence.",
};

export const viewport: Viewport = { themeColor: "#0f141c", colorScheme: "dark" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <a
          href="#main"
          className="absolute top-2 left-2 z-50 -translate-y-20 bg-paper px-4 py-2 font-bold text-ink focus:translate-y-0"
        >
          Skip to the content
        </a>
        {SampleBanner && <SampleBanner />}
        <Header />
        <main id="main" tabIndex={-1} className="outline-none">
          {children}
        </main>
      </body>
    </html>
  );
}
