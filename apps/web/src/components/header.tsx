"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Mark } from "./glyphs";

const links = [
  { href: "/", label: "Recorded run", match: ["/", "/evidence"] },
  { href: "/workspace", label: "Workspace", match: ["/workspace", "/experiment", "/memory"] },
];

export function Header() {
  const path = usePathname();
  return (
    <header className="border-b border-rule">
      <div className="mx-auto flex max-w-[84rem] items-center gap-4 px-4 py-1.5 sm:gap-8 sm:px-8">
        <Link href="/" className="figure flex items-center gap-2 text-2xl">
          <Mark />
          Forkcast
        </Link>
        <nav aria-label="Main" className="ml-auto flex gap-4 text-sm sm:gap-6">
          {links.map(({ href, label, match }) => (
            <Link
              key={href}
              href={href}
              aria-current={match.includes(path) ? "page" : undefined}
              className="flex min-h-11 items-center border-b-2 border-transparent text-dim hover:text-paper aria-[current]:border-paper aria-[current]:text-paper"
            >
              {label}
            </Link>
          ))}
        </nav>
      </div>
    </header>
  );
}
