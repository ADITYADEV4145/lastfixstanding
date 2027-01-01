/* eslint-disable @next/next/no-img-element -- the site is a static export, so there is no image server to optimise these. */

export type Pose = "calm" | "type" | "dead" | "win";

/** A figure from public/art. The words next to it say the same, so it has no text of its own. */
export const Art = ({ name, className }: { name: string; className?: string }) => (
  <img src={`/art/${name}.webp`} alt="" className={className} />
);

/** The whole computer, for use next to a name in a list. */
export const Figure = ({ pose, className = "size-14" }: { pose: Pose; className?: string }) => (
  <Art name={`${pose}-full`} className={`shrink-0 object-contain ${className}`} />
);
