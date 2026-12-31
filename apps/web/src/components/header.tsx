"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { NAME } from "@/lib/brand";
import { Mark } from "./glyphs";

const links: { href: string; label: string; short?: string; match: string[]; wide?: boolean }[] = [
  { href: "/", label: "Recorded run", short: "Run", match: ["/", "/evidence"] },
  { href: "/#break", label: "Try to break it", match: [], wide: true },
  { href: "/title", label: "Defend the title", short: "Title", match: ["/title"] },
  { href: "/workspace", label: "Workspace", match: ["/workspace", "/experiment", "/memory"] },
];

export function Header() {
  const path = usePathname();
  return (
    <header className="border-b border-rule">
      <div className="page flex h-14 items-center gap-4 sm:gap-8">
        <Link href="/" className="figure flex items-center gap-2 whitespace-nowrap text-lead sm:text-head-s">
          <Mark />
          <span className="max-[22rem]:sr-only">{NAME}</span>
        </Link>
        <nav aria-label="Main" className="ml-auto flex gap-3 sm:gap-6">
          {links.map(({ href, label, short, match, wide }) => (
            <Link
              key={href}
              href={href}
              aria-current={match.includes(path) ? "page" : undefined}
              className={`-mb-px h-14 ${wide ? "hidden sm:flex" : "flex"} items-center border-b-2 border-transparent text-dim hover:text-paper aria-[current]:border-paper aria-[current]:text-paper`}
            >
              {short ? (
                <>
                  <span className="sm:hidden">{short}</span>
                  <span className="max-sm:hidden">{label}</span>
                </>
              ) : (
                label
              )}
            </Link>
          ))}
        </nav>
      </div>
    </header>
  );
}
