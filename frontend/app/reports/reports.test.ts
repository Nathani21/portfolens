import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  canRetry,
  cleanTicker,
  errorMessage,
  formatDate,
  parseAnswer,
  parseReport,
  reportHref,
  sendUntilReady,
  shortcutTickers,
  type Reply,
} from "./reports.ts";

const REPORT = {
  ticker: "AAPL",
  company: "Apple Inc.",
  period_end: "2026-09-26",
  url: "https://www.sec.gov/Archives/report.htm",
};

describe("cleanTicker", () => {
  it("tidies what the visitor typed", () => {
    assert.equal(cleanTicker(" aapl "), "AAPL");
    assert.equal(cleanTicker("brk.b"), "BRK.B");
  });
  for (const raw of [null, undefined, "", " ", "1A", "A B", "TOOLONGTICKER", "<b>", "../x"]) {
    it(`refuses ${JSON.stringify(raw)}`, () => assert.equal(cleanTicker(raw), null));
  }
});

describe("reportHref", () => {
  it("points at the Reports page", () => {
    assert.equal(reportHref("BRK.B"), "/reports?ticker=BRK.B");
    assert.equal(reportHref("A&B"), "/reports?ticker=A%26B");
  });
});

describe("shortcutTickers", () => {
  it("offers the visitor's own companies, up to 12", () => {
    assert.deepEqual(shortcutTickers([{ ticker: "XOM" }]), ["XOM"]);
    assert.equal(shortcutTickers(Array.from({ length: 50 }, (_, i) => ({ ticker: `T${i}` }))).length, 12);
  });
  it("offers the demo's otherwise", () => {
    for (const holdings of [null, undefined, []]) assert.equal(shortcutTickers(holdings)[0], "AAPL");
  });
});

describe("formatDate", () => {
  it("writes the date out, whatever the visitor's time zone", () => {
    assert.equal(formatDate("2026-09-26"), "26 September 2026");
  });
  it("leaves anything else alone", () => {
    for (const text of ["", "soon", "2026-13-45", "2026-02-30", "2026-04-31"]) assert.equal(formatDate(text), text);
  });
});

describe("parseReport", () => {
  it("reads the backend's reply", () => {
    assert.deepEqual(parseReport(REPORT), {
      ticker: "AAPL",
      company: "Apple Inc.",
      periodEnd: "2026-09-26",
      url: REPORT.url,
    });
  });
  it("only links to the SEC", () => {
    for (const url of ["javascript:alert(1)", "https://www.sec.gov.example.com/", undefined]) {
      assert.equal(parseReport({ ...REPORT, url })?.url, null);
    }
  });
  it("refuses anything else", () => {
    for (const body of [null, "text", [], {}, { ...REPORT, company: 5 }]) assert.equal(parseReport(body), null);
  });
});

describe("parseAnswer", () => {
  it("reads an answer with its quotes", () => {
    const body = {
      answer: "It made $478.8 billion.",
      quotes: [{ text: "Total net sales $ 478,834", section: "Financial Statements", table: "in millions" }],
      reason: null,
    };
    assert.deepEqual(parseAnswer(body), { text: body.answer, quotes: body.quotes, reason: null });
  });
  it("drops broken quotes and a leading bullet point", () => {
    const quotes = [null, "text", { text: "" }, { text: "\u2022Credit risks" }];
    assert.deepEqual(parseAnswer({ answer: null, quotes, reason: "Why" }), {
      text: null,
      quotes: [{ text: "Credit risks", section: "The report", table: null }],
      reason: "Why",
    });
  });
  it("is null when there's nothing to show", () => {
    for (const body of [null, "text", {}, { answer: " ", quotes: "no", reason: 5 }]) assert.equal(parseAnswer(body), null);
  });
});

describe("errorMessage", () => {
  it("uses the backend's words when it sent some", () => {
    assert.equal(errorMessage({ status: 404, body: { detail: "No report." } }), "No report.");
    assert.equal(errorMessage({ status: 502, body: null }), "The API returned 502.");
    assert.equal(errorMessage({ status: 422, body: { detail: [{}] } }), "The API returned 422.");
  });
});

describe("canRetry", () => {
  it("offers another try only when it could help", () => {
    for (const status of [429, 500, 502, 503, 504]) assert.equal(canRetry(status), true);
    for (const status of [200, 400, 404]) assert.equal(canRetry(status), false);
  });
});

describe("sendUntilReady", () => {
  /** Send these statuses in turn (the last one repeats) and count what happened. */
  async function run(statuses: number[], cancelAfter = Infinity, tries?: number) {
    let sent = 0;
    let waited = 0;
    const reply = await sendUntilReady(
      async (): Promise<Reply> => ({ status: statuses[Math.min(sent++, statuses.length - 1)], body: null }),
      { pause: async () => {}, onWaiting: () => waited++, isCancelled: () => sent >= cancelAfter, tries },
    );
    return { status: reply?.status ?? null, sent, waited };
  }

  it("returns the first reply that isn't 503", async () => {
    assert.deepEqual(await run([200]), { status: 200, sent: 1, waited: 0 });
    assert.deepEqual(await run([503, 503, 200]), { status: 200, sent: 3, waited: 2 });
    assert.deepEqual(await run([503, 404]), { status: 404, sent: 2, waited: 1 });
  });
  it("gives up in the end", async () => {
    assert.deepEqual(await run([503], Infinity, 3), { status: 503, sent: 3, waited: 2 });
  });
  it("stops when it's cancelled", async () => {
    assert.deepEqual(await run([503], 1), { status: null, sent: 1, waited: 0 });
  });
});
