"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

// The shape follows Toolbar Dock by Ruixen UI on 21st.dev: one floating bar of icons, with the name of an icon above it.
const icons = {
  runs: "M4 6h16M4 12h10M4 18h13",
  memory: "M13 3 5 14h6l-1 7 9-12h-6z",
  champion: "M4 18 3 7l5 4 4-7 4 7 5-4-1 11z",
  play: "M8 4v16l12-8z",
  leave: "M14 4h5v16h-5M4 12h10m-4-4 4 4-4 4",
};

const Icon = ({ name }: { name: keyof typeof icons }) => (
  <svg
    viewBox="0 0 24 24"
    width="22"
    height="22"
    aria-hidden="true"
    fill="none"
    stroke="currentColor"
    strokeWidth="2"
    strokeLinecap="round"
    strokeLinejoin="round"
  >
    <path d={icons[name]} />
  </svg>
);

const links = [
  { href: "/workspace", label: "Experiments", icon: "runs" },
  { href: "/memory", label: "Failure memory", icon: "memory" },
  { href: "/title", label: "Champion", icon: "champion" },
  { href: "/#break", label: "Break a fix", icon: "play" },
] as const;

const item =
  "group relative flex h-12 min-w-11 items-center justify-center gap-2 rounded-[0.8rem] px-2.5 font-semibold hover:bg-panel aria-[current]:bg-raise aria-[current]:text-blue";
const tip =
  "pointer-events-none absolute bottom-[calc(100%+0.8rem)] left-1/2 -translate-x-1/2 translate-y-1 rounded-sm bg-paper px-3 py-1 text-note whitespace-nowrap text-ink opacity-0 transition group-hover:translate-y-0 group-hover:opacity-100 group-focus-visible:translate-y-0 group-focus-visible:opacity-100 motion-reduce:transition-none";

/** The owner's taskbar. It stays at the bottom of the screen on every page of the workspace. */
export function Dock({ onLeave }: { onLeave: () => void }) {
  const path = usePathname();
  return (
    <nav
      aria-label="Workspace"
      className="card fixed bottom-4 left-1/2 z-40 flex -translate-x-1/2 items-center gap-1 p-1.5 shadow-[0_0_0_1px_var(--color-rule),0_20px_40px_-14px_#16224a80]!"
    >
      {links.map(({ href, label, icon }) => {
        const here = path === href;
        return (
          <Link key={href} href={href} aria-current={here ? "page" : undefined} className={item}>
            <Icon name={icon} />
            <span className={here ? "max-sm:sr-only" : tip}>{label}</span>
          </Link>
        );
      })}
      <span aria-hidden="true" className="mx-1 h-7 w-px bg-rule" />
      <button type="button" className={item} onClick={onLeave}>
        <Icon name="leave" />
        <span className={tip}>Sign out</span>
      </button>
      <a href="/workspace#new" className="button button-main h-12 whitespace-nowrap max-sm:px-3">
        New run
      </a>
    </nav>
  );
}
