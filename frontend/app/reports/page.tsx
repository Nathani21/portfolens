import type { Metadata } from "next";
import { Suspense } from "react";
import ReportsView from "./reports-view";

export const metadata: Metadata = {
  title: "Company reports · Portfolens",
  description: "Ask questions about a company's annual report and see where each answer comes from",
};

/** /reports?ticker=AAPL: ask questions about a company's annual report. */
export default function ReportsPage() {
  // The build needs this boundary, because the view reads the address (useSearchParams).
  return (
    <Suspense fallback={<p className="p-6 text-neutral-400">Loading…</p>}>
      <ReportsView />
    </Suspense>
  );
}
