"""Portfolens API."""

import os

from fastapi import FastAPI, HTTPException, Query, Request
from pydantic import BaseModel, Field

from agent import clean_question
from answers import answer_question
from holdings_input import MAX_HOLDINGS, holdings_from_body
from layout_agent import layout_from_env
from llm import make_planner_client
from local_env import load_local_env
from portfolio import portfolio_summary
from prices import (
    InvalidTicker,
    PriceError,
    UnknownTicker,
    clean_ticker,
    make_price_service,
    parse_tickers,
)
from rate_limit import RateLimiter, client_key, limits_from_env
from ui_builders import (
    create_dashboard_messages,
    update_dashboard_message,
)

app = FastAPI(title="Portfolens API")
load_local_env()  # before anything reads keys; real environment variables win
prices, PRICE_MODE = make_price_service()
planner = make_planner_client()
# "plan": the AI picks ready-made sections. "a2ui": the AI writes the components.
AI_LAYOUT = layout_from_env(os.environ.get("AI_LAYOUT"))
limiter = RateLimiter(limits_from_env())


@app.get("/health")
def health():
    """Report that the API is running, and whether prices are live or demo."""
    return {"status": "ok", "prices": PRICE_MODE, "ai": "on" if planner else "off"}


@app.get("/quotes")
def get_quotes(tickers: str = Query(..., description="Comma-separated, e.g. AAPL,MSFT")):
    """Current price and previous close for each ticker.

    Tickers without a price are listed in "errors" instead of failing the request.
    """
    try:
        symbols = parse_tickers(tickers)
    except InvalidTicker as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    found, errors = prices.quotes(symbols)
    return {
        "mode": PRICE_MODE,
        "quotes": {
            ticker: {"price": quote.price, "prev_close": quote.prev_close}
            for ticker, quote in found.items()
        },
        "errors": errors,
    }


@app.get("/history/{ticker}")
def get_history(ticker: str, days: int = Query(30, ge=5, le=365)):
    """Daily closing prices for one ticker over the last `days` calendar days."""
    try:
        symbol = clean_ticker(ticker)
        bars = prices.history(symbol, days)
    except InvalidTicker as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    except UnknownTicker as error:
        raise HTTPException(status_code=404, detail=str(error)) from None
    except PriceError as error:
        raise HTTPException(status_code=502, detail=str(error)) from None
    return {"mode": PRICE_MODE, "ticker": symbol, "bars": bars}


class Portfolio(BaseModel):
    """A body carrying the visitor's holdings. None (or no body) means the demo portfolio.

    Each holding is {"ticker", "shares", "avg_cost"}; holdings_input checks them.
    max_length stops an oversized list before it's parsed.
    """

    holdings: list[dict] | None = Field(default=None, max_length=MAX_HOLDINGS)


@app.get("/dashboard")
def get_dashboard():
    """A2UI messages that draw the demo portfolio dashboard.

    Holdings without a price still appear in the "missing" note, not as an error.
    Holdings without history get an empty sparkline.
    """
    summary, history = load_portfolio()
    return {"messages": create_dashboard_messages(summary, PRICE_MODE, history)}


@app.post("/dashboard")
def post_dashboard(body: Portfolio):
    """Like GET /dashboard, for the holdings in the body. Nothing is stored."""
    summary, history = load_portfolio(body.holdings)
    return {"messages": create_dashboard_messages(summary, PRICE_MODE, history)}


@app.get("/dashboard/update")
def get_dashboard_update():
    """Fresh numbers for the dashboard as one A2UI updateDataModel message.

    Only the data model is replaced; the layout the browser already drew stays,
    so the page doesn't jump. Prices come from the same cache as /dashboard.
    """
    summary, history = load_portfolio()
    return {"messages": [update_dashboard_message(summary, PRICE_MODE, history)]}


@app.post("/dashboard/update")
def post_dashboard_update(body: Portfolio):
    """Like GET /dashboard/update, for the holdings in the body. Nothing is stored."""
    summary, history = load_portfolio(body.holdings)
    return {"messages": [update_dashboard_message(summary, PRICE_MODE, history)]}


class Question(Portfolio):
    """The body of POST /ask: the question, plus the visitor's holdings if they have any."""

    question: str


@app.post("/ask")
def ask(body: Question, request: Request):
    """Answer a question with A2UI messages for a surface the AI arranged.

    AI_LAYOUT decides whether the AI picks sections or writes the components;
    either way all numbers come from our code. If the AI is off or its reply
    is unusable, the full dashboard comes back with a reason.
    When the AI is on, questions are rate limited (429 with a message).
    """
    try:
        question = clean_question(body.question)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    # Checked before the rate limit, so a typo in the holdings doesn't use up a
    # question; prices are fetched after it, so refused requests cost nothing.
    holdings = holdings_or_400(body.holdings)
    if planner is not None:
        visitor = client_key(
            request.headers.get("x-forwarded-for"),
            request.client.host if request.client else None,
        )
        refusal = limiter.check(visitor)
        if refusal:
            raise HTTPException(status_code=429, detail=refusal)
    summary, history = portfolio_for(holdings)
    return answer_question(question, summary, PRICE_MODE, history, planner, AI_LAYOUT)


def holdings_or_400(holdings_data):
    """The visitor's checked holdings (demo when None), or HTTP 400 with a message."""
    try:
        return holdings_from_body(holdings_data)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None


def portfolio_for(holdings):
    """The summary and each holding's daily closes for checked holdings."""
    found, _errors = prices.quotes([h.ticker for h in holdings])
    return portfolio_summary(holdings, found), closes_by_ticker(holdings)


def load_portfolio(holdings_data=None):
    """Check what the browser sent (None = demo portfolio), then load prices."""
    return portfolio_for(holdings_or_400(holdings_data))


def closes_by_ticker(holdings, days=30):
    """Daily closes for each holding's sparkline. A ticker whose history fails is skipped.

    In live mode this is one Massive call per ticker, cached for 12 hours.
    """
    closes = {}
    for holding in holdings:
        try:
            bars = prices.history(holding.ticker, days)
        except PriceError:
            continue
        closes[holding.ticker] = [bar["close"] for bar in bars]
    return closes
