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
    <header className="page relative z-50 pt-4">
      <div className="card flex h-14 items-center gap-3 px-3 sm:gap-8 sm:px-5">
        <Link href="/" className="flex items-center gap-2 font-bold whitespace-nowrap sm:text-lead">
          <Mark size={38} />
          <span className="max-[25rem]:sr-only">{NAME}</span>
        </Link>
        <nav aria-label="Main" className="ml-auto flex sm:gap-2">
          {links.map(({ href, label, short, match, wide }) => (
            <Link
              key={href}
              href={href}
              aria-current={match.includes(path) ? "page" : undefined}
              className={`h-10 ${wide ? "hidden sm:flex" : "flex"} items-center rounded-sm px-1.5 text-dim hover:text-paper aria-[current]:font-semibold aria-[current]:text-blue sm:px-2.5`}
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
