# Portfolens

![CI](https://github.com/Nathani21/portfolens/actions/workflows/ci.yml/badge.svg)

A stock portfolio dashboard where an AI agent builds the view with Google's A2UI protocol.

**Live demo:** https://portfolens-nathani.vercel.app (demo prices, not real market data)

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

Without API keys the backend runs in **demo mode** with made-up prices for AAPL, MSFT, NVDA, GOOGL and AMZN. For live prices, set both keys in the terminal before starting it:
```
$env:FINNHUB_API_KEY = "your-finnhub-key"
$env:MASSIVE_API_KEY = "your-massive-key"
```
Check http://127.0.0.1:8000/health: `"prices"` says `demo` or `live`.

## AI answers

Portfolens can ask Google Gemini to arrange the dashboard around a question ("What moved most today?"). Gemini only chooses which sections to show plus a title and summary; every number comes from Portfolens's own code.

**Status (v1.0):** switched off on the live site. New Google AI Studio keys (starting `AQ.`) are currently rejected by the Gemini API with `401 ACCESS_TOKEN_TYPE_UNSUPPORTED`, a known Google-side issue. Until that's fixed, the ask box shows the full dashboard and says why. Turning it on needs no code change: set `GEMINI_API_KEY` and `GEMINI_MODEL` on the backend.

To try it locally, set both in the terminal that runs uvicorn, then check `http://127.0.0.1:8000/health` shows `"ai": "on"`.

**Limits:** each visitor gets 5 questions a minute and 30 a day; the whole site gets 20 a minute and 200 a day (configurable with the `ASK_*` environment variables).

**Privacy:** on Gemini's free tier, Google may use prompts to improve its products. Portfolens only sends your question and the demo holdings, so don't type anything personal into the ask box.