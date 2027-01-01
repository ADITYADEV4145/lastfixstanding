import type { Metadata, Viewport } from "next";
import { SampleBanner } from "#transport";
import { Footer } from "@/components/footer";
import { Header } from "@/components/header";
import { NAME, TAGLINE } from "@/lib/brand";
import "./globals.css";

const title = `${NAME}: run every fix before you pick one`;
const description = `${NAME} forks one saved computer for every possible fix to a bug, has a coding agent write each one, and runs the same tests on all of them. Read a recorded run and check the evidence.`;
// Link previews need a full address, and only the person who deploys knows it.
const site = process.env.LASTFIX_SITE_URL;

export const metadata: Metadata = {
  ...(site && { metadataBase: new URL(site) }),
  title: { default: title, template: `%s | ${NAME}` },
  description,
  openGraph: {
    type: "website",
    siteName: NAME,
    title,
    description,
    ...(site && {
      images: [
        {
          url: "/social-card.png",
          width: 1200,
          height: 630,
          alt: `${TAGLINE} Two cartoon computers are broken and the one between them wears a crown.`,
        },
      ],
    }),
  },
  twitter: { card: "summary_large_image", ...(site && { images: ["/social-card.png"] }) },
};

export const viewport: Viewport = { themeColor: "#b4dbff", colorScheme: "light" };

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
        <Footer />
      </body>
    </html>
  );
}
