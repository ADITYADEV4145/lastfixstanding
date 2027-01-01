import { NAME, SOURCE } from "@/lib/brand";

/** What this is, where it runs and where the code is, at the end of every page. */
export function Footer() {
  return (
    <footer className="border-t border-rule">
      <div className="page flex flex-col gap-x-14 gap-y-3 py-8 text-note text-dim md:flex-row md:items-center md:justify-between">
        <p className="max-w-[76ch]">
          {NAME} is a personal agent for bugs, built for Fly.io Hack-mas 2026. It is made to live on a Fly.io Sprite and
          fork one for every fix. It reaches GitHub and its model through Sprites connectors, so their keys stay out of
          the Sprites.
        </p>
        <a href={SOURCE} className="link link-alone shrink-0 text-paper">
          Read the source code
        </a>
      </div>
    </footer>
  );
}
