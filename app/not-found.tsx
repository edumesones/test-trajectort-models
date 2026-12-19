import Link from "next/link";

export default function NotFound() {
  return (
    <div className="space-y-3">
      <h1 className="text-2xl font-semibold">Page not found</h1>
      <Link href="/" className="text-sm text-accent underline">
        Go to the start page
      </Link>
    </div>
  );
}
