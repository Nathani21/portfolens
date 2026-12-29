# Portfolens

![CI](https://github.com/Nathani21/portfolens/actions/workflows/ci.yml/badge.svg)

A stock portfolio dashboard where an AI agent builds the view with Google's A2UI protocol. You can also ask about a US company's annual report, and see the exact words each answer comes from.

**Live demo:** https://portfolens-nathani.vercel.app (demo prices, not real market data). Company reports are real: [try NVIDIA's](https://portfolens-nathani.vercel.app/reports?ticker=NVDA).

[![The Reports page for NVIDIA: a table of revenue, net income and earnings per share for three years, and an AI answer about revenue with two quotes from the report under it](docs/reports.png)](https://portfolens-nathani.vercel.app/reports?ticker=NVDA)

> The API runs on Render's free plan and sleeps after 15 minutes without visitors. The first visit after that can take about a minute; refresh if you see an error.

## Structure
- `backend/`: FastAPI API (Python 3.13)
- `frontend/`: Next.js app

## Run locally
**Backend**
```
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn main:app --reload
```

**Frontend**
```
cd frontend
npm install
npm run dev
```

Without API keys the backend runs in **demo mode** with made-up prices for AAPL, MSFT, NVDA, GOOGL and AMZN. For live prices, copy `backend/.env.example` to `backend/.env` (git-ignored) and fill in `FINNHUB_API_KEY` and `MASSIVE_API_KEY`, then start uvicorn. Real environment variables win over the file.

Live prices are for local use only: the free Finnhub and Massive plans are personal-use licences, so the public site shows demo prices.

Check http://127.0.0.1:8000/health: `"prices"` says `demo` or `live`.

## Company reports

`GET /reports/AAPL` finds a US company's latest annual report (10-K) and splits it into its sections, such as Risk Factors. The Reports page (`/reports?ticker=AAPL`) lets visitors ask questions about it, and each holding on the dashboard links to its own.

`POST /reports/AAPL/ask` with `{"question": "What are the biggest risks?"}` answers a question from that report. Portfolens finds the best-matching passages by keyword and sends only those to the AI, then checks what comes back:

- **Quotes:** every sentence of the answer must come with its own quote. A quote is shown only if its exact words are in the report, as the report's own sentence, with the section it's from. Quotes stop after about 80 words, and one from late in a very long sentence starts at the quoted part, so words around it can be missing; "…" marks where.
- **Numbers:** a sentence with a number, or its unit, that isn't in the quotes is left out. If that leaves nothing, only the quotes are shown. The report's own year is the one exception. A close rounding is fine, such as 416.2 billion for 416,161 million. Amounts, years and dates are kept apart, and so are dollars, other currencies and numbers of shares. A loss can't pass for a profit, though "rose" and "fell" aren't checked. For a table row, the unit comes from the table's heading (if it isn't clear, the row's numbers can't be used), and the heading ("in millions", and the years if found) is sent with the quote. Numbers spelled out as words aren't checked, nor is whether the AI matched a figure to the right year.
- **No AI, or a reply that fails the checks:** you get the best-matching passages instead.

The answer's wording is still the AI's, so it can be wrong; for example, it could say "rose" where the report says "fell". Trust the quotes, not the sentence.

**Key figures:** above the question box, the page shows revenue, net income and earnings per share for each year in the report (usually three). They're the values the company labelled for the SEC, with no AI involved. Only the latest report is used, because older ones can be from before a share split or a correction. A figure is left out if the company didn't label it in a way Portfolens knows, and "Revenue from customers" can be less than total revenue.

More about reports:

- **Source:** EDGAR, the US Securities and Exchange Commission's public database. It's free and needs no key.
- **Setup:** set `SEC_CONTACT_EMAIL` on the backend. The SEC asks every program for a contact email, so it's sent with each request to them and nowhere else. Leave it empty to switch reports off.
- **Limits:** at most 5 requests a second go to the SEC (it allows 10). Reports are read one at a time in the background and kept for a day. While one is being read the API answers 503, so ask again after a few seconds.
- **Not covered:** foreign companies (20-F and 40-F reports). If a report's headings can't be recognised, or only appear in an index (as with GE, Intel and Citigroup), it comes back as one section called "Full report". Text before the first heading is kept as "Start of the report".

## AI answers

Ask a question ("What moved most today?") and an AI chooses how to arrange the dashboard: which sections to show (summary cards, all holdings, biggest moves, or specific holdings), plus a short title and a one-sentence summary.

**Where the numbers come from:** every price, value and percentage on screen is calculated by Portfolens. The AI never supplies figures: a title containing digits is replaced and a summary containing digits is dropped. The summary is still AI-written text, so it can be wrong; for example, it could describe a move in words that doesn't match the numbers below it. Trust the numbers, not the sentence.

**Providers:** set one pair of environment variables on the backend.

| Provider | Variables |
|---|---|
| OpenRouter (used first if set) | `OPENROUTER_API_KEY`, `OPENROUTER_MODEL` (one model, or several separated by commas, best first), optional `OPENROUTER_TIMEOUT_MS` |
| Google Gemini | `GEMINI_API_KEY`, `GEMINI_MODEL`, optional `GEMINI_TIMEOUT_MS` |

With neither set, the ask box shows the full dashboard and says AI answers are off. New Google AI Studio keys (starting `AQ.`) are currently rejected by the Gemini API with `401 ACCESS_TOKEN_TYPE_UNSUPPORTED`, a known Google-side issue, which is why OpenRouter was added.

**Layout modes (`AI_LAYOUT`):**
- `plan` (default): the AI picks from four ready-made sections (summary cards, all holdings, biggest moves, specific holdings).
- `a2ui`: the AI writes the A2UI components itself, from nine of Portfolens's components. Every component is checked before it's drawn: only allowed types and properties; figures only through bindings to Portfolens's data (any word the AI writes that contains a digit is removed, though it could still spell a number out in words); one holding per component; required properties present; and at least one data binding. If a layout fails a check or takes too long, the AI gets one more try in `plan` mode, which is much quicker, and only then is the full dashboard shown. The backend logs why (`AI layout rejected: ...` or `AI call failed: ...`).

The live site uses `a2ui`.

**Live site:** AI answers are on, using free models on OpenRouter, because new Gemini keys are currently rejected.

**Try it locally:** put the variables in `backend/.env` (see above), then restart uvicorn. The AI client is created when the backend starts, so changes need a restart. Check that `http://127.0.0.1:8000/health` shows `"ai": "on"`.

**Speed:** free models are often busy, and the list changes often, so pick them by timing them rather than using `openrouter/free`, which chooses at random. On 26 December 2026 `nvidia/nemotron-3.5-super-vl:free` took 4 to 19 seconds to design a screen and about 2 seconds in `plan` mode. A question gets up to 21 seconds for a design and 6 more for a plan; it can use two of your daily free requests. Models that can't switch off their thinking step are refused, except through `openrouter/free`.

**Limits:**
- Per IP address: 5 questions a minute and 30 a day. People sharing one IP address (an office or a mobile network) share this allowance.
- Whole site: 20 a minute and 200 a day by default. The live site sets `ASK_GLOBAL_PER_DAY=45` to stay under OpenRouter's free cap of 50 requests a day.
- Configure them with `ASK_PER_CLIENT_PER_MINUTE`, `ASK_PER_CLIENT_PER_DAY`, `ASK_GLOBAL_PER_MINUTE` and `ASK_GLOBAL_PER_DAY`.
- Counters live in the backend's memory: they reset when it restarts (Render's free plan restarts it after idling), and each backend process counts separately. They guard the free AI quota against casual overuse; they are not a hard budget.

**Visitors' own OpenRouter accounts:** set `FRONTEND_URL` (the site's address, e.g. `http://localhost:3000`) on the backend and a **Connect OpenRouter** button appears under the question box. Once connected, a visitor's questions use their own free allowance instead of the site's, and only free models, so it never spends their credits. The key Portfolens asks for has a $1 limit and expires after 30 days. It's kept in a cookie that page scripts can't read, and is never stored on the server or logged. Leave `FRONTEND_URL` empty to switch this off.

**Privacy:** Portfolens stores nothing. On the Reports page, the AI provider receives your question, the company's name and passages from its public report, but none of your holdings. On the dashboard: your holdings stay in your browser and are sent with each request. When you ask a question there, the AI provider receives the question plus each holding's ticker. With demo prices it also gets each holding's share of the portfolio and today's change; with live prices it gets no figures at all, because price licences don't allow passing them on. It never receives your share counts, purchase prices or dollar amounts. Free AI tiers may log prompts or use them to improve their models, so leave out anything you'd rather keep private.