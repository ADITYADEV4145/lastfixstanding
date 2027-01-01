import { Scene } from "./scene";

/** What this is, at the top of the first page. `children` are the two things a visitor can do next. */
export function Hero({ children }: { children: React.ReactNode }) {
  return (
    <section aria-labelledby="what" className="overflow-hidden pt-7">
      <div className="page relative z-10 text-center">
        <h1 id="what" className="hero figure">
          Three fixes go in. <em className="block text-blue">One is left standing.</em>
        </h1>
        <p className="mx-auto mt-3 max-w-[36rem] text-lead">
          A personal agent for bugs. It tries every fix on its own Fly.io Sprite and breaks the weak ones before you
          merge.
        </p>
        <p className="mt-4 mb-5 flex flex-wrap justify-center gap-3">{children}</p>
      </div>
      <Scene />
    </section>
  );
}
