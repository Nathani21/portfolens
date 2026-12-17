// Run with `npm test` (node --test; Node strips the types, no extra packages).
import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  MAX_HOLDINGS,
  STORAGE_KEY,
  checkHolding,
  loadHoldings,
  parseCsv,
  parseNumber,
  saveHoldings,
  splitCsvLine,
  suggestionsFor,
  toCsv,
  upsertHolding,
  type Holding,
  type KeyValueStore,
} from "./holdings.ts";

const AAPL: Holding = { ticker: "AAPL", shares: 10, avg_cost: 150 };

describe("parseNumber", () => {
  it("reads plain numbers, dollar signs and thousands commas", () => {
    assert.equal(parseNumber(" 12 "), 12);
    assert.equal(parseNumber("$1,234.50"), 1234.5);
    assert.equal(parseNumber(7), 7);
  });
  it("gives NaN for anything else", () => {
    for (const raw of ["", "  ", "lots", null, undefined, {}]) {
      assert.ok(Number.isNaN(parseNumber(raw)), String(raw));
    }
  });
});

describe("checkHolding", () => {
  it("cleans the ticker and numbers", () => {
    assert.deepEqual(checkHolding(" aapl ", "10", "$150"), { holding: AAPL });
  });
  it("allows zero cost and the limits themselves", () => {
    assert.ok("holding" in checkHolding("AAPL", 1, 0));
    assert.ok("holding" in checkHolding("AAPL", 1_000_000_000, 10_000_000));
  });
  const bad: [unknown, unknown, unknown, RegExp][] = [
    ["", 1, 1, /Enter a ticker/],
    ["AA PL", 1, 1, /isn't a valid ticker/],
    ["<b>", 1, 1, /isn't a valid ticker/],
    ["AAPL", "lots", 1, /must be numbers/],
    ["AAPL", Infinity, 1, /must be numbers/],
    ["AAPL", 0, 1, /more than 0/],
    ["AAPL", 1_000_000_001, 1, /at most 1,000,000,000/],
    ["AAPL", 1, -1, /can't be negative/],
    ["AAPL", 1, 10_000_001, /at most \$10,000,000/],
  ];
  for (const [ticker, shares, cost, message] of bad) {
    it(`rejects ${String(ticker)} / ${String(shares)} / ${String(cost)}`, () => {
      const result = checkHolding(ticker, shares, cost);
      assert.ok("error" in result);
      assert.match(result.error, message);
    });
  }
});

describe("upsertHolding", () => {
  it("adds a new ticker at the end", () => {
    const msft = { ticker: "MSFT", shares: 1, avg_cost: 1 };
    assert.deepEqual(upsertHolding([AAPL], msft), [AAPL, msft]);
  });
  it("replaces the same ticker in place", () => {
    const updated = { ...AAPL, shares: 20 };
    assert.deepEqual(upsertHolding([AAPL], updated), [updated]);
  });
});

describe("splitCsvLine", () => {
  it("handles quotes, commas inside quotes and escaped quotes", () => {
    assert.deepEqual(splitCsvLine('AAPL, "1,000" ,"say ""hi"""'), ["AAPL", "1,000", 'say "hi"']);
  });
});

describe("parseCsv", () => {
  it("reads a file with a header in any column order", () => {
    const { holdings, errors } = parseCsv("Symbol,Avg Cost,Quantity\naapl,150,10\n");
    assert.deepEqual(errors, []);
    assert.deepEqual(holdings, [AAPL]);
  });
  it("doesn't mistake a holding named like a column for a header", () => {
    // Regression (CodeRabbit on #30): COST is Costco's ticker and also a header alias.
    assert.deepEqual(parseCsv("COST,10,150"), { holdings: [{ ticker: "COST", shares: 10, avg_cost: 150 }], errors: [] });
    assert.deepEqual(parseCsv("PRICE,1,2\nAAPL,10,150").holdings.map((h) => h.ticker), ["PRICE", "AAPL"]);
  });
  it("reads a file without a header as ticker, shares, avg_cost", () => {
    assert.deepEqual(parseCsv("AAPL,10,150").holdings, [AAPL]);
  });
  it("handles Windows line endings, blank lines, a byte-order mark and quoted thousands", () => {
    const { holdings, errors } = parseCsv('﻿ticker,shares,avg_cost\r\n\r\nAAPL,"1,000","$150"\r\n');
    assert.deepEqual(errors, []);
    assert.deepEqual(holdings, [{ ticker: "AAPL", shares: 1000, avg_cost: 150 }]);
  });
  it("lists every bad line with its line number and keeps the good ones", () => {
    const { holdings, errors } = parseCsv("ticker,shares,avg_cost\nAAPL,10,150\nMSFT,0,1\nAAPL,1,1\n");
    assert.deepEqual(holdings, [AAPL]);
    assert.deepEqual(errors, ["Line 3: MSFT: shares must be more than 0.", "Line 4: AAPL appears more than once."]);
  });
  it("needs all three columns when there is a header", () => {
    assert.deepEqual(parseCsv("ticker,shares\nAAPL,10").errors, [
      "The header needs ticker, shares and avg_cost columns.",
    ]);
  });
  it("says so when there's nothing in it", () => {
    assert.deepEqual(parseCsv("\n\n").errors, ["No holdings found."]);
  });
  it("refuses more than the limit", () => {
    const rows = Array.from({ length: MAX_HOLDINGS + 1 }, (_, i) => `T${i},1,1`).join("\n");
    assert.match(parseCsv(rows).errors.at(-1) ?? "", /up to 50 holdings/);
  });
  it("reads back what toCsv writes", () => {
    const list = [AAPL, { ticker: "BRK.B", shares: 0.5, avg_cost: 0 }];
    assert.deepEqual(parseCsv(toCsv(list)), { holdings: list, errors: [] });
  });
});

/** An in-memory stand-in for localStorage. */
function fakeStore(initial: Record<string, string> = {}): KeyValueStore & { data: Record<string, string> } {
  const data = { ...initial };
  return {
    data,
    getItem: (key) => data[key] ?? null,
    setItem: (key, value) => {
      data[key] = value;
    },
    removeItem: (key) => {
      delete data[key];
    },
  };
}

describe("saving in the browser", () => {
  it("saves and loads the same list", () => {
    const store = fakeStore();
    saveHoldings(store, [AAPL]);
    assert.deepEqual(loadHoldings(store), [AAPL]);
  });
  it("null or an empty list means back to the demo", () => {
    const store = fakeStore({ [STORAGE_KEY]: "[]" });
    saveHoldings(store, [AAPL]);
    saveHoldings(store, null);
    assert.equal(store.data[STORAGE_KEY], undefined);
    assert.equal(loadHoldings(store), null);
  });
  it("treats unreadable or invalid saved data as no holdings", () => {
    for (const raw of ["not json", "{}", "[]", '[{"ticker":"AAPL","shares":-1,"avg_cost":1}]']) {
      assert.equal(loadHoldings(fakeStore({ [STORAGE_KEY]: raw })), null, raw);
    }
  });
  it("never throws when the browser blocks storage", () => {
    const blocked: KeyValueStore = {
      getItem: () => {
        throw new Error("SecurityError");
      },
      setItem: () => {
        throw new Error("QuotaExceededError");
      },
      removeItem: () => {
        throw new Error("SecurityError");
      },
    };
    assert.equal(loadHoldings(blocked), null);
    assert.doesNotThrow(() => saveHoldings(blocked, [AAPL]));
    assert.equal(loadHoldings(undefined), null);
  });
});

describe("suggestionsFor", () => {
  it("uses the demo's largest holding when there's no list", () => {
    assert.deepEqual(suggestionsFor(null), [
      "What moved most today?",
      "Am I up or down overall?",
      "How is NVDA doing?",
      "Show me my biggest holdings",
      "How concentrated is my portfolio?",
    ]);
  });
  it("names the visitor's largest holding by cost", () => {
    const list = [AAPL, { ticker: "TSLA", shares: 3, avg_cost: 600 }, { ticker: "KO", shares: 100, avg_cost: 5 }];
    assert.ok(suggestionsFor(list).includes("How is TSLA doing?")); // 1800 > 1500 > 500
  });
  it("keeps the first on a tie, and works when every cost is zero", () => {
    assert.ok(suggestionsFor([AAPL, { ...AAPL, ticker: "MSFT" }]).includes("How is AAPL doing?"));
    assert.ok(suggestionsFor([{ ...AAPL, avg_cost: 0 }, { ticker: "MSFT", shares: 1, avg_cost: 0 }]).includes("How is AAPL doing?"));
  });
  it("leaves out questions about several holdings when there's only one", () => {
    assert.deepEqual(suggestionsFor([AAPL]), [
      "What moved most today?",
      "Am I up or down overall?",
      "How is AAPL doing?",
    ]);
  });
});
