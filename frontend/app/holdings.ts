/**
 * The visitor's own holdings ("bring your own stocks"): checking, CSV import
 * and export, and saving in this browser. Nothing here talks to the network.
 *
 * The limits match backend/portfolio.py and backend/holdings_input.py, so a
 * list that passes here also passes on the server.
 *
 * Plain .ts (no JSX) so `node --test` can run holdings.test.ts directly.
 */

export type Holding = { ticker: string; shares: number; avg_cost: number };

export const MAX_HOLDINGS = 50;
export const MAX_SHARES = 1_000_000_000;
export const MAX_AVG_COST = 10_000_000;
export const STORAGE_KEY = "portfolens.holdings.v1";

// Same as TICKER_PATTERN in backend/prices.py.
const TICKER = /^[A-Z][A-Z0-9.\-]{0,9}$/;

/** "$1,234.50" or " 12 " -> a number; NaN if it isn't one. */
export function parseNumber(raw: unknown): number {
  if (typeof raw === "number") return raw;
  if (typeof raw !== "string") return Number.NaN;
  const cleaned = raw.trim().replace(/^\$/, "").replaceAll(",", "");
  if (cleaned === "") return Number.NaN;
  return Number(cleaned);
}

/**
 * One holding from what the visitor typed. Returns the holding, or a message
 * saying what's wrong (the same rules the backend uses).
 */
export function checkHolding(
  rawTicker: unknown,
  rawShares: unknown,
  rawAvgCost: unknown,
): { holding: Holding } | { error: string } {
  const ticker = String(rawTicker ?? "").trim().toUpperCase();
  if (!ticker) return { error: "Enter a ticker." };
  if (!TICKER.test(ticker)) return { error: `'${ticker}' isn't a valid ticker.` };
  const shares = parseNumber(rawShares);
  const avgCost = parseNumber(rawAvgCost);
  if (!Number.isFinite(shares) || !Number.isFinite(avgCost)) {
    return { error: `${ticker}: shares and average cost must be numbers.` };
  }
  if (shares <= 0) return { error: `${ticker}: shares must be more than 0.` };
  if (shares > MAX_SHARES) {
    return { error: `${ticker}: shares must be at most ${MAX_SHARES.toLocaleString("en-US")}.` };
  }
  if (avgCost < 0) return { error: `${ticker}: average cost can't be negative.` };
  if (avgCost > MAX_AVG_COST) {
    return { error: `${ticker}: average cost must be at most $${MAX_AVG_COST.toLocaleString("en-US")}.` };
  }
  return { holding: { ticker, shares, avg_cost: avgCost } };
}

/** Add a holding, or replace the one with the same ticker. Returns a new list. */
export function upsertHolding(list: Holding[], holding: Holding): Holding[] {
  const index = list.findIndex((h) => h.ticker === holding.ticker);
  if (index === -1) return [...list, holding];
  return list.map((h, i) => (i === index ? holding : h));
}

/** Split one CSV line, honouring "quoted, fields" and "" escapes. */
export function splitCsvLine(line: string): string[] {
  const fields: string[] = [];
  let field = "";
  let quoted = false;
  for (let i = 0; i < line.length; i++) {
    const char = line[i];
    if (quoted) {
      if (char === '"' && line[i + 1] === '"') {
        field += '"';
        i++;
      } else if (char === '"') {
        quoted = false;
      } else {
        field += char;
      }
    } else if (char === '"') {
      quoted = true;
    } else if (char === ",") {
      fields.push(field.trim());
      field = "";
    } else {
      field += char;
    }
  }
  fields.push(field.trim());
  return fields;
}

const HEADER_NAMES: Record<string, "ticker" | "shares" | "avg_cost"> = {
  ticker: "ticker",
  symbol: "ticker",
  shares: "shares",
  quantity: "shares",
  qty: "shares",
  avg_cost: "avg_cost",
  "avg cost": "avg_cost",
  "average cost": "avg_cost",
  cost: "avg_cost",
  price: "avg_cost",
};

/**
 * Holdings from CSV text. With a header row, columns can be in any order
 * (ticker/symbol, shares/quantity, avg_cost/cost/price); without one the
 * order is ticker, shares, avg_cost. Every problem is listed with its line.
 */
export function parseCsv(text: string): { holdings: Holding[]; errors: string[] } {
  const lines = text
    .replace(/^﻿/, "") // byte-order mark some spreadsheet apps add
    .split(/\r?\n/)
    .map((line, i) => ({ number: i + 1, fields: splitCsvLine(line) }))
    .filter(({ fields }) => fields.some((f) => f !== ""));

  let columns = { ticker: 0, shares: 1, avg_cost: 2 };
  const first = lines[0]?.fields.map((f) => f.toLowerCase());
  // A header names a column and isn't itself a valid holding: "COST,10,150"
  // (Costco) is data even though "cost" is also a column name.
  const firstIsHolding =
    lines[0] !== undefined && "holding" in checkHolding(lines[0].fields[0], lines[0].fields[1], lines[0].fields[2]);
  if (first && !firstIsHolding && first.some((f) => f in HEADER_NAMES)) {
    const found: Partial<typeof columns> = {};
    first.forEach((name, i) => {
      const key = HEADER_NAMES[name];
      if (key && found[key] === undefined) found[key] = i;
    });
    if (found.ticker === undefined || found.shares === undefined || found.avg_cost === undefined) {
      return { holdings: [], errors: ["The header needs ticker, shares and avg_cost columns."] };
    }
    columns = found as typeof columns;
    lines.shift();
  }

  const holdings: Holding[] = [];
  const errors: string[] = [];
  for (const { number, fields } of lines) {
    const result = checkHolding(fields[columns.ticker], fields[columns.shares], fields[columns.avg_cost]);
    if ("error" in result) {
      errors.push(`Line ${number}: ${result.error}`);
    } else if (holdings.some((h) => h.ticker === result.holding.ticker)) {
      errors.push(`Line ${number}: ${result.holding.ticker} appears more than once.`);
    } else {
      holdings.push(result.holding);
    }
  }
  if (holdings.length === 0 && errors.length === 0) errors.push("No holdings found.");
  if (holdings.length > MAX_HOLDINGS) {
    errors.push(`Portfolens handles up to ${MAX_HOLDINGS} holdings; this file has ${holdings.length}.`);
  }
  return { holdings, errors };
}

/** The holdings as CSV with a header row, ready to download and import again. */
export function toCsv(holdings: Holding[]): string {
  const rows = holdings.map((h) => `${h.ticker},${h.shares},${h.avg_cost}`);
  return ["ticker,shares,avg_cost", ...rows].join("\n") + "\n";
}

/** What the browser's storage needs to offer (localStorage, or a fake in tests). */
export type KeyValueStore = Pick<Storage, "getItem" | "setItem" | "removeItem">;

/**
 * The saved holdings, or null for the demo portfolio. Anything unreadable,
 * edited by hand into something invalid, or blocked by the browser is treated
 * as "no saved holdings" instead of breaking the page.
 */
export function loadHoldings(store: KeyValueStore | undefined): Holding[] | null {
  try {
    const raw = store?.getItem(STORAGE_KEY);
    if (!raw) return null;
    const data: unknown = JSON.parse(raw);
    if (!Array.isArray(data) || data.length === 0 || data.length > MAX_HOLDINGS) return null;
    let holdings: Holding[] = [];
    for (const item of data) {
      const result = checkHolding(item?.ticker, item?.shares, item?.avg_cost);
      if ("error" in result) return null;
      holdings = upsertHolding(holdings, result.holding);
    }
    return holdings;
  } catch {
    return null;
  }
}

/** Save the holdings, or forget them when null (back to the demo). Never throws. */
export function saveHoldings(store: KeyValueStore | undefined, holdings: Holding[] | null): void {
  try {
    if (holdings === null || holdings.length === 0) store?.removeItem(STORAGE_KEY);
    else store?.setItem(STORAGE_KEY, JSON.stringify(holdings));
  } catch {
    // Private browsing or a full disk: the list still works until the tab closes.
  }
}

// The demo portfolio's largest holding (backend/portfolio.py DEMO_HOLDINGS:
// NVDA, 25 shares at $90, has the biggest cost).
const DEMO_LARGEST = "NVDA";

/**
 * The suggested questions under the ask box. Each one shows a different kind
 * of answer, and the "How is ... doing?" one names the visitor's largest
 * holding by cost (prices aren't known here; cost is close enough to pick a
 * question). Questions about several holdings only appear when there are several.
 */
export function suggestionsFor(holdings: Holding[] | null): string[] {
  let largest = DEMO_LARGEST;
  if (holdings && holdings.length > 0) {
    largest = holdings.reduce((best, h) =>
      h.shares * h.avg_cost > best.shares * best.avg_cost ? h : best,
    ).ticker;
  }
  const several = holdings === null || holdings.length > 1;
  return [
    "What moved most today?",
    "Am I up or down overall?",
    `How is ${largest} doing?`,
    ...(several ? ["Show me my biggest holdings", "How concentrated is my portfolio?"] : []),
  ];
}
