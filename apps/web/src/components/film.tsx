import { SOURCE } from "@/lib/brand";

/** The launch film. It loads only when somebody presses play. */
export const Film = () => (
  <section id="film" aria-labelledby="film-title" className="page scroll-mt-4">
    <h2 id="film-title" className="figure text-head-l">
      Break it first
    </h2>
    <p className="mt-3 max-w-[60ch] text-dim">
      Why an agent that writes fixes needs another program that tries to ruin them. 81 seconds, with sound.
    </p>
    <video
      className="mt-6 aspect-video w-full rounded-sm bg-paper"
      controls
      playsInline
      preload="none"
      width={1280}
      height={720}
      poster="/film/poster.jpg"
      aria-label="Launch film of Last Fix Standing"
    >
      <source src="/film/launch.mp4" type="video/mp4" />
      <track kind="captions" src="/film/launch.vtt" srcLang="en" label="English" />
    </video>
    <p className="mt-3 text-note text-dim">
      Archive footage, and a narrator made with ElevenLabs.{" "}
      <a className="link" href={`${SOURCE}/blob/main/docs/FILM.md`}>
        Sources and licences
      </a>
    </p>
  </section>
);
