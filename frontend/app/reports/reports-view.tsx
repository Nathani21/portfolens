"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import AskBox from "../ask-box";
import type { Holding } from "../holdings";
import { getHoldings, getServerHoldings, subscribeHoldings } from "../holdings-store";
import Logo from "../logo";
import {
  REPORT_QUESTIONS,
  canRetry,
  cleanTicker,
  errorMessage,
  figureYears,
  formatDate,
  formatFigure,
  parseAnswer,
  parseReport,
  reportHref,
  sendUntilReady,
  shortcutTickers,
  type Answer,
  type KeyFigure,
  type Reply,
  type Report,
} from "./reports";

const RETRY_MS = 3_000;
const BUTTON =
  "inline-flex h-10 shrink-0 items-center rounded-lg border border-neutral-700 bg-neutral-900 px-4 text-sm text-neutral-100 hover:border-sky-500 disabled:opacity-50";

/** Call our API. Only a lost connection throws; error replies come back with their status. */
async function send(path: string, init: RequestInit): Promise<Reply> {
  const response = await fetch(path, init);
  return { status: response.status, body: await response.json().catch(() => null) };
}

const pause = () => new Promise<void>((resolve) => window.setTimeout(resolve, RETRY_MS));

/** Pick a company, then ask about its latest annual report. The company is in the address. */
export default function ReportsView() {
  const asked = useSearchParams().get("ticker");
  const ticker = cleanTicker(asked);
  const holdings = useSyncExternalStore<Holding[] | null | undefined>(
    subscribeHoldings,
    getHoldings,
    getServerHoldings,
  );

  return (
    <main className="w-full px-4 py-10 sm:px-6 lg:px-10 2xl:px-16">
      <header className="mb-6 flex flex-wrap items-center justify-between gap-4">
        <h1 className="flex items-center gap-3 text-2xl font-bold tracking-tight text-neutral-100">
          <Logo className="h-8 w-auto" />
          Company reports
        </h1>
        <Link href="/" className={BUTTON}>
          Back to your portfolio
        </Link>
      </header>
      <p className="mb-6 max-w-3xl text-neutral-400">
        US companies publish a detailed report every year. Ask a question about one, and see the exact words
        each answer comes from.
      </p>
      {/* The keys start each part afresh for a new company, so nothing about the last one stays */}
      <CompanyPicker key={`picker-${ticker}`} current={ticker} shortcuts={shortcutTickers(holdings)} />
      {asked && !ticker && (
        <p role="alert" className="text-red-400">
          That isn&apos;t a valid ticker. Try one like AAPL.
        </p>
      )}
      {ticker && <CompanyReport key={`report-${ticker}`} ticker={ticker} />}
    </main>
  );
}

type CompanyPickerProps = { current: string | null; shortcuts: string[] };

/** A ticker box, and a button for each of the visitor's holdings. */
function CompanyPicker({ current, shortcuts }: CompanyPickerProps) {
  const router = useRouter();
  const [typed, setTyped] = useState(current ?? "");
  const ticker = cleanTicker(typed);

  return (
    <form
      className="mb-8"
      onSubmit={(event) => {
        event.preventDefault();
        if (ticker) router.push(reportHref(ticker));
      }}
    >
      <label htmlFor="ticker" className="mb-2 block text-sm font-medium text-neutral-300">
        Company ticker
      </label>
      <div className="flex gap-2">
        <input
          id="ticker"
          value={typed}
          onChange={(event) => setTyped(event.target.value)}
          maxLength={10}
          placeholder="AAPL"
          autoComplete="off"
          autoCapitalize="characters"
          spellCheck={false}
          className="h-10 w-32 rounded-md border border-neutral-700 bg-neutral-900 px-3 text-sm uppercase text-neutral-100 placeholder:text-neutral-500 focus:outline-none focus:ring-2 focus:ring-sky-500"
        />
        <button type="submit" disabled={!ticker} className={BUTTON}>
          Open report
        </button>
      </div>
      <nav aria-label="Your companies" className="mt-3 flex flex-wrap gap-2">
        {shortcuts.map((shortcut) => (
          <Link
            key={shortcut}
            href={reportHref(shortcut)}
            aria-current={shortcut === current ? "page" : undefined}
            className={`rounded-full border px-3 py-1 text-xs hover:border-sky-500 ${
              shortcut === current ? "border-sky-500 text-sky-300" : "border-neutral-700 text-neutral-300"
            }`}
          >
            {shortcut}
          </Link>
        ))}
      </nav>
    </form>
  );
}

type LoadState =
  | { kind: "loading" }
  | { kind: "ready"; report: Report }
  | { kind: "error"; message: string; canRetry: boolean };

/** One company's report: opens it, then takes questions. */
function CompanyReport({ ticker }: { ticker: string }) {
  const [load, setLoad] = useState<LoadState>({ kind: "loading" });
  const [attempt, setAttempt] = useState(0); // goes up when the visitor tries again

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;

    async function open() {
      try {
        const reply = await sendUntilReady(() => send(`/api/reports/${encodeURIComponent(ticker)}`, { signal }), {
          pause,
          onWaiting: () => {}, // the page already says it's reading
          isCancelled: () => signal.aborted,
        });
        if (!reply) return;
        const report = reply.status === 200 ? parseReport(reply.body) : null;
        setLoad(report ? { kind: "ready", report } : { kind: "error", message: errorMessage(reply), canRetry: canRetry(reply.status) });
      } catch {
        if (signal.aborted) return;
        setLoad({ kind: "error", message: "Couldn't reach Portfolens. Try again in a moment.", canRetry: true });
      }
    }

    open();
    return () => controller.abort();
  }, [ticker, attempt]);

  function tryAgain() {
    setLoad({ kind: "loading" });
    setAttempt((count) => count + 1);
  }

  if (load.kind === "loading") {
    return (
      <p role="status" className="text-neutral-400">
        Reading {ticker}&apos;s annual report… The first time can take up to a minute.
      </p>
    );
  }
  if (load.kind === "error") {
    return (
      <div className="flex flex-wrap items-center gap-4">
        <p role="alert" className="text-red-400">
          {load.message}
        </p>
        {load.canRetry && (
          <button type="button" onClick={tryAgain} className={BUTTON}>
            Try again
          </button>
        )}
      </div>
    );
  }

  const { report } = load;
  return (
    <section aria-labelledby="company">
      <h2 id="company" className="text-xl font-bold tracking-tight text-neutral-100">
        {report.company}
      </h2>
      <p className="mb-4 mt-1 text-sm text-neutral-400">
        Annual report for the year ended {formatDate(report.periodEnd)}
        {report.url && (
          <>
            {" · "}
            <a
              href={report.url}
              target="_blank"
              rel="noopener noreferrer"
              className="text-sky-300 underline hover:text-sky-200"
            >
              Read it on the SEC&apos;s site
            </a>
          </>
        )}
      </p>
      {report.figures.length > 0 && <KeyFigures figures={report.figures} />}
      <Questions ticker={ticker} />
    </section>
  );
}

/** The company's main figures for each year in the report. They come from the SEC, not from the AI. */
function KeyFigures({ figures }: { figures: KeyFigure[] }) {
  const years = figureYears(figures);
  return (
    <div className="mb-6 max-w-4xl">
      {/* Scrolls sideways on its own if a phone is too narrow, instead of the whole page */}
      <div className="overflow-x-auto rounded-2xl border border-neutral-800 bg-neutral-900">
        <table className="w-full text-sm">
          <caption className="sr-only">Key figures by year</caption>
          <thead>
            <tr className="border-b border-neutral-800 text-neutral-400">
              <th scope="col" className="px-3 py-3 text-left font-medium sm:px-4">
                Year ended
              </th>
              {years.map((year) => (
                <th key={year} scope="col" className="whitespace-nowrap px-2 py-3 text-right font-medium sm:px-4">
                  {formatDate(year, "month")}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {figures.map((figure) => (
              <tr key={figure.name} className="border-b border-neutral-800 last:border-b-0">
                <th scope="row" className="px-3 py-3 text-left font-medium text-neutral-300 sm:px-4">
                  {figure.name}
                </th>
                {years.map((year) => {
                  const value = figure.years.find((item) => item.periodEnd === year)?.value;
                  return (
                    <td key={year} className="whitespace-nowrap px-2 py-3 text-right font-mono text-neutral-100 sm:px-4">
                      {value === undefined ? "–" : formatFigure(value, figure.unit)}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-2 text-xs text-neutral-400">
        Straight from the company&apos;s filing with the SEC, with no AI. T, B and M are trillions, billions and millions.
      </p>
    </div>
  );
}

/** The question box, and the latest answer. */
function Questions({ ticker }: { ticker: string }) {
  const [busy, setBusy] = useState(false);
  const [waiting, setWaiting] = useState(false); // the server is reading the report again
  const [error, setError] = useState<string | null>(null);
  const [shown, setShown] = useState<{ question: string; answer: Answer } | null>(null);
  const controller = useRef<AbortController | null>(null);

  // Leaving the company stops a question that's still on its way.
  useEffect(() => () => controller.current?.abort(), []);

  async function ask(question: string) {
    controller.current?.abort();
    const { signal } = (controller.current = new AbortController());
    setBusy(true);
    setError(null);
    setShown(null);
    try {
      const request = {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question }),
        signal,
      };
      const reply = await sendUntilReady(() => send(`/api/reports/${encodeURIComponent(ticker)}/ask`, request), {
        pause,
        onWaiting: () => setWaiting(true),
        isCancelled: () => signal.aborted,
      });
      if (!reply) return;
      const answer = reply.status === 200 ? parseAnswer(reply.body) : null;
      if (answer) setShown({ question, answer });
      else setError(errorMessage(reply));
    } catch {
      if (!signal.aborted) setError("Couldn't reach Portfolens. Try again in a moment.");
    } finally {
      if (!signal.aborted) {
        setBusy(false);
        setWaiting(false);
      }
    }
  }

  return (
    <>
      <AskBox onAsk={ask} busy={busy} suggestions={REPORT_QUESTIONS} label="Ask about this report" />
      {/* Always on the page, so screen readers announce what changes inside it */}
      <div aria-live="polite">
        {busy && (
          <p className="text-neutral-400">
            {waiting ? "Reading the report again first…" : "Looking through the report…"}
          </p>
        )}
        {shown && <AnswerCard question={shown.question} answer={shown.answer} />}
      </div>
      {error && (
        <p role="alert" className="text-red-400">
          {error}
        </p>
      )}
    </>
  );
}

/** An answer, with the report's own words under it. */
function AnswerCard({ question, answer }: { question: string; answer: Answer }) {
  return (
    <article className="max-w-4xl rounded-2xl border border-sky-900 bg-sky-950/40 px-5 py-5 sm:px-6">
      <h3 className="text-sm font-medium text-neutral-400">{question}</h3>
      {answer.text && <p className="mt-2 text-lg text-neutral-100">{answer.text}</p>}
      {answer.reason && <p className="mt-2 text-sm text-neutral-300">{answer.reason}</p>}
      {answer.quotes.length > 0 && (
        <>
          <h4 className="mt-5 text-xs font-semibold uppercase tracking-wider text-sky-300">From the report</h4>
          <ul className="mt-3 flex flex-col gap-4">
            {answer.quotes.map((quote, index) => (
              <li key={index} className="border-l-2 border-sky-800 pl-4">
                <blockquote className="break-words text-neutral-200">{quote.text}</blockquote>
                <p className="mt-1 text-xs text-neutral-400">
                  {quote.section}
                  {quote.table && ` · table: ${quote.table}`}
                </p>
              </li>
            ))}
          </ul>
        </>
      )}
      {answer.text && (
        <p className="mt-5 text-xs text-neutral-400">
          The answer is written by AI, so check it against the quotes. It isn&apos;t investment advice.
        </p>
      )}
    </article>
  );
}
