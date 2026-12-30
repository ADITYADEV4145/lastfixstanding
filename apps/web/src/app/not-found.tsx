import Link from "next/link";

export default function NotFound() {
  return (
    <div className="mx-auto max-w-[84rem] px-4 py-16 sm:px-8">
      <h1 className="figure text-[2.5rem]">There is no page here</h1>
      <p className="mt-3">
        <Link href="/">Go to the recorded run</Link>
      </p>
    </div>
  );
}
