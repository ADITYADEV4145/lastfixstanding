import Link from "next/link";

export const TitleTeaser = () => (
  <p className="page mt-10 text-lead">
    Think your fix would survive all of this?{" "}
    <Link href="/title" className="link">
      Challenge the reigning champion
    </Link>
  </p>
);
