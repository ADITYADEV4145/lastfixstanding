import Link from "next/link";

export default function NotFound() {
  return (
    <div className="page py-16">
      <h1 className="figure text-head-l">There is no page here</h1>
      <p className="mt-3">
        <Link href="/">Go to the recorded run</Link>
      </p>
    </div>
  );
}
