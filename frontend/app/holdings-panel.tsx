"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { checkHolding, MAX_HOLDINGS, parseCsv, toCsv, upsertHolding, type Holding } from "./holdings";

type Props = {
  /** The visitor's holdings, or null while the demo portfolio is shown. */
  holdings: Holding[] | null;
  /** Called with the new list, or null to go back to the demo portfolio. */
  onChange: (holdings: Holding[] | null) => void;
};

const INPUT =
  "rounded-md border border-neutral-700 bg-neutral-900 px-3 py-2 text-sm text-neutral-100 placeholder:text-neutral-500 focus:outline-none focus:ring-2 focus:ring-sky-500";
const BUTTON =
  "rounded-md border border-neutral-700 bg-neutral-900 px-3 py-2 text-sm text-neutral-100 hover:border-sky-500 disabled:opacity-50";

/**
 * "Your stocks": add, update and remove holdings, import or export a CSV, or
 * go back to the demo. The list lives in this browser only (see holdings.ts);
 * the dashboard sends it with each request and the server stores nothing.
 */
export default function HoldingsPanel({ holdings, onChange }: Props) {
  const [ticker, setTicker] = useState("");
  const [shares, setShares] = useState("");
  const [avgCost, setAvgCost] = useState("");
  const [formError, setFormError] = useState<string | null>(null);
  const [csvText, setCsvText] = useState("");
  const [csvErrors, setCsvErrors] = useState<string[]>([]);

  const list = holdings ?? [];
  const full = list.length >= MAX_HOLDINGS;
  // Reading a file takes a moment; the list may change meanwhile, so the
  // import checks the latest holdings, not the ones from when it started.
  const latestHoldings = useRef(holdings);
  useEffect(() => {
    latestHoldings.current = holdings;
  }, [holdings]);

  function add(event: FormEvent) {
    event.preventDefault();
    const result = checkHolding(ticker, shares, avgCost);
    if ("error" in result) {
      setFormError(result.error);
      return;
    }
    const exists = list.some((h) => h.ticker === result.holding.ticker);
    if (full && !exists) {
      setFormError(`Portfolens handles up to ${MAX_HOLDINGS} holdings.`);
      return;
    }
    onChange(upsertHolding(list, result.holding));
    setTicker("");
    setShares("");
    setAvgCost("");
    setFormError(null);
  }

  function remove(tickerToRemove: string) {
    const next = list.filter((h) => h.ticker !== tickerToRemove);
    if (next.length === 0 && !window.confirm("That's your last holding. Remove it and show the demo portfolio?")) {
      return;
    }
    onChange(next.length > 0 ? next : null);
  }

  function edit(holding: Holding) {
    setTicker(holding.ticker);
    setShares(String(holding.shares));
    setAvgCost(String(holding.avg_cost));
    setFormError(null);
  }

  /** Replace the list with the CSV's holdings, but only if every line is valid. */
  function importCsv(text: string) {
    const { holdings: imported, errors } = parseCsv(text);
    setCsvErrors(errors);
    if (errors.length > 0) return;
    // Importing replaces the list, which can't be undone.
    const current = latestHoldings.current;
    if (current && !window.confirm(`Replace your ${current.length} holdings with the ${imported.length} in this CSV?`)) {
      return;
    }
    onChange(imported);
    setCsvText("");
  }

  function backToDemo() {
    if (window.confirm("Remove your holdings from this browser and show the demo portfolio?")) {
      onChange(null);
    }
  }

  async function importFile(file: File | undefined) {
    if (!file) return;
    if (file.size > 100_000) {
      setCsvErrors(["That file is too big for a list of holdings (100 KB at most)."]);
      return;
    }
    const before = latestHoldings.current;
    const text = await file.text();
    // The list changed while the file was read (e.g. "Back to demo"): don't import over that.
    if (latestHoldings.current !== before) {
      setCsvErrors(["Your list changed while the file was loading. Import it again if you still want it."]);
      return;
    }
    importCsv(text);
  }

  function downloadCsv() {
    const url = URL.createObjectURL(new Blob([toCsv(list)], { type: "text/csv" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = "portfolens-holdings.csv";
    link.click();
    URL.revokeObjectURL(url);
  }

  return (
    <details className="mb-6 rounded-xl border border-neutral-800 bg-neutral-950 px-4 py-3">
      <summary className="cursor-pointer text-sm font-medium text-neutral-200">
        Your stocks ·{" "}
        <span className="text-neutral-400">
          {holdings ? `${holdings.length} holding${holdings.length === 1 ? "" : "s"}` : "showing the demo portfolio"}
        </span>
      </summary>

      <div className="mt-4 space-y-5">
        <p className="text-sm text-neutral-400">
          Saved only in this browser and sent with each request; Portfolens stores nothing. When you ask
          a question, the AI provider gets the question and each holding&apos;s ticker, share of the
          portfolio and today&apos;s change (never your share counts, costs or dollar amounts); free AI
          tiers may log what they receive. Demo prices cover AAPL, MSFT, NVDA, GOOGL and AMZN; other tickers
          need your own price keys (coming soon).
        </p>

        {list.length > 0 && (
          <ul className="divide-y divide-neutral-800 rounded-lg border border-neutral-800">
            {list.map((h) => (
              <li key={h.ticker} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-3 py-2 text-sm">
                <span className="w-20 font-semibold text-neutral-100">{h.ticker}</span>
                <span className="font-mono text-neutral-300">{h.shares} shares</span>
                <span className="font-mono text-neutral-300">avg ${h.avg_cost}</span>
                <span className="ml-auto flex gap-2">
                  <button type="button" className={BUTTON} onClick={() => edit(h)}>
                    Edit
                  </button>
                  <button type="button" className={BUTTON} onClick={() => remove(h.ticker)}>
                    Remove
                  </button>
                </span>
              </li>
            ))}
          </ul>
        )}

        <form onSubmit={add} className="space-y-2" aria-label="Add or update a holding">
          <div className="flex flex-wrap gap-2">
            <label className="sr-only" htmlFor="holding-ticker">Ticker</label>
            <input id="holding-ticker" className={`${INPUT} w-28`} placeholder="Ticker" value={ticker}
              onChange={(e) => setTicker(e.target.value)} maxLength={10} autoComplete="off" />
            <label className="sr-only" htmlFor="holding-shares">Shares</label>
            <input id="holding-shares" className={`${INPUT} w-28`} placeholder="Shares" inputMode="decimal"
              value={shares} onChange={(e) => setShares(e.target.value)} />
            <label className="sr-only" htmlFor="holding-cost">Average cost</label>
            <input id="holding-cost" className={`${INPUT} w-36`} placeholder="Avg cost ($)" inputMode="decimal"
              value={avgCost} onChange={(e) => setAvgCost(e.target.value)} />
            <button type="submit" className="rounded-md bg-sky-500 px-4 py-2 text-sm font-medium text-neutral-950">
              Add or update
            </button>
          </div>
          {formError && <p role="alert" className="text-sm text-red-400">{formError}</p>}
        </form>

        <div className="space-y-2">
          <label htmlFor="holdings-csv" className="block text-sm text-neutral-300">
            Or paste a CSV (ticker, shares, avg_cost). Importing replaces the list.
          </label>
          <textarea id="holdings-csv" className={`${INPUT} h-24 w-full font-mono`} value={csvText}
            onChange={(e) => setCsvText(e.target.value)} placeholder={"ticker,shares,avg_cost\nAAPL,10,150"} />
          <div className="flex flex-wrap items-center gap-2">
            <button type="button" className={BUTTON} disabled={!csvText.trim()} onClick={() => importCsv(csvText)}>
              Import pasted CSV
            </button>
            <label className={`${BUTTON} cursor-pointer`}>
              Import a .csv file
              <input type="file" accept=".csv,text/csv" className="sr-only"
                onChange={(e) => {
                  importFile(e.target.files?.[0]);
                  e.target.value = ""; // so the same file can be picked again
                }} />
            </label>
            <button type="button" className={BUTTON} disabled={list.length === 0} onClick={downloadCsv}>
              Download as CSV
            </button>
            <button type="button" className={`${BUTTON} ml-auto`} disabled={!holdings} onClick={backToDemo}>
              Back to demo
            </button>
          </div>
          {csvErrors.length > 0 && (
            <ul role="alert" className="list-disc space-y-1 pl-5 text-sm text-red-400">
              {csvErrors.map((error) => <li key={error}>{error}</li>)}
            </ul>
          )}
        </div>
      </div>
    </details>
  );
}