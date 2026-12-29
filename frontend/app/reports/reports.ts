/**
 * The Reports page's logic: checking what the backend sends, and waiting while
 * it reads a report. No React and no network, so `node --test` can run it.
 */

export type Report = {
  ticker: string;
  company: string;
  /** The last day of the year the report covers, such as "2026-09-26". */
  periodEnd: string;
  /** The report on the SEC's site, or null if the address isn't one of theirs. */
  url: string | null;
  figures: KeyFigure[];
};

/** One of the company's main figures over the years, newest first. */
export type KeyFigure = {
  name: string;
  unit: "USD" | "USD/shares";
  years: { periodEnd: string; value: number }[];
};

export type Quote = {
  text: string;
  section: string;
  /** What the quote's table heading says, such as "in millions", if it's a table row. */
  table: string | null;
};

export type Answer = {
  /** What the AI wrote, or null if nothing it wrote passed the checks. */
  text: string | null;
  quotes: Quote[];
  /** Why something is missing, in words for the visitor. */
  reason: string | null;
};

/** A reply from our API. `body` is null if it wasn't JSON. */
export type Reply = { status: number; body: unknown };

export const REPORT_QUESTIONS = [
  "What are the biggest risks?",
  "How much revenue did it make?",
  "What was net income?",
  "Who are its competitors?",
  "How many employees does it have?",
];

// The demo portfolio (DEMO_HOLDINGS in backend/portfolio.py)
const DEMO_TICKERS = ["AAPL", "MSFT", "NVDA", "GOOGL", "AMZN"];
const MAX_SHORTCUTS = 12;

// Same as TICKER_PATTERN in backend/prices.py.
const TICKER = /^[A-Z][A-Z0-9.\-]{0,9}$/;

/** A ticker from what the visitor typed or the address says, or null if it can't be one. */
export function cleanTicker(raw: string | null | undefined): string | null {
  const ticker = (raw ?? "").trim().toUpperCase();
  return TICKER.test(ticker) ? ticker : null;
}

/** The address of a company's report page. */
export function reportHref(ticker: string): string {
  return `/reports?ticker=${encodeURIComponent(ticker)}`;
}

/** Companies to offer as buttons: the visitor's own, or the demo's. */
export function shortcutTickers(holdings: { ticker: string }[] | null | undefined): string[] {
  const own = (holdings ?? []).map((holding) => holding.ticker);
  return (own.length > 0 ? own : DEMO_TICKERS).slice(0, MAX_SHORTCUTS);
}

/** "2026-09-26" -> "26 September 2026", or "Sep 2026" for "month". Anything else comes back unchanged. */
export function formatDate(iso: string, style: "full" | "month" = "full"): string {
  const date = /^\d{4}-\d{2}-\d{2}$/.test(iso) ? new Date(`${iso}T00:00:00Z`) : null;
  // A day that doesn't exist, such as 30 February, would roll over into the next month
  if (!date || Number.isNaN(date.getTime()) || date.toISOString().slice(0, 10) !== iso) return iso;
  // en-US for the month, because en-GB writes "Sept"
  if (style === "month") return date.toLocaleDateString("en-US", { month: "short", year: "numeric", timeZone: "UTC" });
  return date.toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });
}

const SCALES: [number, string][] = [
  [1e12, "T"],
  [1e9, "B"],
  [1e6, "M"],
];

/** 478834000000 -> "$478.8B", and 8.98 a share -> "$8.98". Losses get a minus. */
export function formatFigure(value: number, unit: KeyFigure["unit"]): string {
  const sign = value < 0 ? "-" : "";
  const size = Math.abs(value);
  if (unit === "USD/shares") return `${sign}$${size.toFixed(2)}`;
  for (const [scale, word] of SCALES) {
    // Compare the rounded number, so 999,960,000 is "$1.0B" and not "$1000.0M"
    if (Number((size / scale).toFixed(1)) >= 1) return `${sign}$${(size / scale).toFixed(1)}${word}`;
  }
  return `${sign}$${Math.round(size).toLocaleString("en-US")}`;
}

/** Every year any figure has, newest first: the table's columns. */
export function figureYears(figures: KeyFigure[]): string[] {
  const ends = figures.flatMap((figure) => figure.years.map((year) => year.periodEnd));
  return [...new Set(ends)].sort().reverse();
}

/** The value as an object whose fields can be looked at safely. */
function fields(value: unknown): Record<string, unknown> {
  return typeof value === "object" && value !== null ? (value as Record<string, unknown>) : {};
}

/** The text, or null if it's empty or not text. */
function textOrNull(value: unknown): string | null {
  return typeof value === "string" && value.trim() ? value.trim() : null;
}

/** The report's key figures. Any that aren't whole are left out. */
function parseFigures(raw: unknown): KeyFigure[] {
  return (Array.isArray(raw) ? raw : []).flatMap((item): KeyFigure[] => {
    const { name, unit, years } = fields(item);
    if (typeof name !== "string" || (unit !== "USD" && unit !== "USD/shares")) return [];
    const checked = (Array.isArray(years) ? years : []).flatMap((rawYear) => {
      const { period_end, value } = fields(rawYear);
      return typeof period_end === "string" && typeof value === "number" ? [{ periodEnd: period_end, value }] : [];
    });
    return checked.length > 0 ? [{ name, unit, years: checked }] : [];
  });
}

/** The backend's reply about a report, or null if it isn't one. */
export function parseReport(body: unknown): Report | null {
  const { ticker, company, period_end, url, figures } = fields(body);
  if (typeof ticker !== "string" || typeof company !== "string" || typeof period_end !== "string") return null;
  const isSec = typeof url === "string" && url.startsWith("https://www.sec.gov/");
  return { ticker, company, periodEnd: period_end, url: isSec ? url : null, figures: parseFigures(figures) };
}

/** The backend's reply to a question, or null if there's nothing in it to show. */
export function parseAnswer(body: unknown): Answer | null {
  const { answer, quotes, reason } = fields(body);
  const checked = (Array.isArray(quotes) ? quotes : []).flatMap((raw): Quote[] => {
    const quote = fields(raw);
    // Some quotes start with the report's own bullet point
    const text = textOrNull(quote.text)?.replace(/^[\u2022\s]+/, "");
    return text ? [{ text, section: textOrNull(quote.section) ?? "The report", table: textOrNull(quote.table) }] : [];
  });
  const result = { text: textOrNull(answer), quotes: checked, reason: textOrNull(reason) };
  return result.text || result.reason || checked.length > 0 ? result : null;
}

/** What to tell the visitor about a reply that isn't a success. */
export function errorMessage({ status, body }: Reply): string {
  return textOrNull(fields(body).detail) ?? `The API returned ${status}.`;
}

/** Whether sending the same request again could work: not for a company that has no report, say. */
export function canRetry(status: number): boolean {
  return status === 429 || status >= 500;
}

type WaitOptions = {
  /** Resolves after a pause. */
  pause: () => Promise<void>;
  /** Called each time the backend says it's still reading. */
  onWaiting: () => void;
  isCancelled: () => boolean;
  tries?: number;
};

/**
 * Send a request again while the backend answers 503 ("still reading this
 * report"), and return the first other reply. After `tries` it returns the 503,
 * and null if it was cancelled.
 */
export async function sendUntilReady(
  send: () => Promise<Reply>,
  { pause, onWaiting, isCancelled, tries = 10 }: WaitOptions,
): Promise<Reply | null> {
  for (let attempt = 1; ; attempt++) {
    const reply = await send();
    if (isCancelled()) return null;
    if (reply.status !== 503 || attempt >= tries) return reply;
    onWaiting();
    await pause();
    if (isCancelled()) return null;
  }
}
