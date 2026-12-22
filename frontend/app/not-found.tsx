import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = {
  title: "Page not found · Portfolens",
};

/** The 404 page: shown for any URL that doesn't match a page. */
export default function NotFound() {
  return (
    <main className="flex w-full flex-1 flex-col items-center justify-center gap-4 px-4 py-16 text-center">
      <p className="text-sm text-neutral-400">404</p>
      <h1 className="text-2xl font-bold tracking-tight text-neutral-100">
        This page isn&apos;t in the portfolio
      </h1>
      <p className="text-neutral-400">The link may be broken, or the page may have moved.</p>
      <Link
        href="/"
        className="mt-2 inline-flex h-10 items-center rounded-lg border border-neutral-700 bg-neutral-900 px-4 text-neutral-100 hover:border-sky-500"
      >
        Go to the dashboard
      </Link>
    </main>
  );
}
