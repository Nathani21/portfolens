"""Portfolens API."""

import logging
import os

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, Field

from agent import clean_question
from answers import answer_question
from edgar import (
    WAIT_S,
    Edgar,
    ReportError,
    ReportNotFound,
    ReportNotReady,
    contact_from_env,
)
from holdings_input import MAX_HOLDINGS, holdings_from_body
from layout_agent import layout_from_env
from llm import LLMError, exchange_code, make_planner_client, visitor_client
from local_env import load_local_env
from openrouter_auth import (
    KEY_MAX_AGE,
    LOGIN_MAX_AGE,
    authorize_url,
    clean_key,
    frontend_url_from_env,
    login_from_cookie,
    new_login,
)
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
from report_answers import answer_from, search_report
from ui_builders import (
    create_dashboard_messages,
    update_dashboard_message,
)

logger = logging.getLogger(__name__)
app = FastAPI(title="Portfolens API")
load_local_env()  # before anything reads keys; real environment variables win
prices, PRICE_MODE = make_price_service()
planner = make_planner_client()
# "plan": the AI picks ready-made sections. "a2ui": the AI writes the components.
AI_LAYOUT = layout_from_env(os.environ.get("AI_LAYOUT"))
limiter = RateLimiter(limits_from_env())
# Visitors who connected OpenRouter use their own allowance, not ours. These
# looser limits only stop one person from filling the few AI slots.
OWN_KEY_LIMITS = {
    "per_client_per_minute": 10,
    "per_client_per_day": 300,
    "global_per_minute": 60,
    "global_per_day": 5000,
}
own_key_limiter = RateLimiter(OWN_KEY_LIMITS)
FRONTEND_URL = frontend_url_from_env(os.environ.get("FRONTEND_URL"))
KEY_COOKIE = "portfolens_openrouter_key"
LOGIN_COOKIE = "portfolens_openrouter_login"
PREVIEW_LENGTH = 160  # characters of each report section
REPORT_WAIT_S = 4  # for a question, which also needs time for the AI (ANSWER_SECONDS)
SEC_CONTACT = contact_from_env(os.environ.get("SEC_CONTACT_EMAIL"))
reports = Edgar(SEC_CONTACT) if SEC_CONTACT else None
# Reading a report is heavy work for a small server, and uses the SEC's too.
report_limiter = RateLimiter(
    {"per_client_per_minute": 20, "per_client_per_day": 300, "global_per_minute": 60, "global_per_day": 5000},
    messages={
        "global_per_day": "Portfolens has read a lot of reports today. Try again tomorrow.",
        "global_per_minute": "Lots of people are reading reports right now. Try again in a minute.",
        "per_client_per_day": "You've reached today's limit for reports. Come back tomorrow.",
        "per_client_per_minute": "You're opening reports quickly. Try again in a minute.",
    },
)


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
    A visitor who connected OpenRouter is answered with their own key.
    """
    try:
        question = clean_question(body.question)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    # Checked before the rate limit, so a typo in the holdings doesn't use up a
    # question; prices are fetched after it, so refused requests cost nothing.
    holdings = holdings_or_400(body.holdings)
    client, own_key = ai_client_for(request)
    summary, history = portfolio_for(holdings)
    answer = answer_question(question, summary, PRICE_MODE, history, client, AI_LAYOUT)
    return with_own_key_hint(answer, own_key)


def ai_client_for(request):
    """(client, own key or None) for one question. Raises 429 when the visitor is over a limit.

    The client is the visitor's own OpenRouter account if they connected one, else ours (None = AI is off).
    """
    own_key = clean_key(request.cookies.get(KEY_COOKIE)) if FRONTEND_URL else None
    client = visitor_client(own_key) if own_key else planner
    if client is not None:
        refusal = (own_key_limiter if own_key else limiter).check(visitor_id(request))
        if refusal:
            raise HTTPException(status_code=429, detail=refusal)
    return client, own_key


def with_own_key_hint(answer, own_key):
    """Tell visitors who use their own account what to try when the AI didn't answer."""
    if own_key and answer["fallback"]:
        answer["reason"] += " If this keeps happening, disconnect OpenRouter and connect it again."
    return answer


@app.get("/reports/{ticker}")
def get_report(ticker: str, request: Request):
    """The company's latest annual report: where it is and what's in each section.

    503 means it's still being read: the browser should ask again in a few seconds.
    """
    report = load_report(ticker, request)
    return {
        "ticker": report.company.ticker,
        "company": report.company.name,
        "period_end": report.period_end,
        "filed": report.filed,
        "url": report.url,
        "figures": [
            {
                "name": figure.name,
                "unit": figure.unit,
                "years": [{"period_end": year.period_end, "value": year.value} for year in figure.years],
            }
            for figure in report.figures
        ],
        "sections": [
            {
                "item": section.item,
                "title": section.title,
                "words": len(section.text.split()),
                "preview": " ".join(section.text.split())[:PREVIEW_LENGTH],
            }
            for section in report.sections
        ],
    }


class ReportQuestion(BaseModel):
    """The body of POST /reports/{ticker}/ask."""

    question: str


@app.post("/reports/{ticker}/ask")
def ask_report(ticker: str, body: ReportQuestion, request: Request):
    """Answer a question from the company's latest annual report, with checked quotes.

    503 means the report is still being read, and doesn't use up a question.
    """
    try:
        question = clean_question(body.question, "the report")
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    report = load_report(ticker, request, REPORT_WAIT_S)
    passages = search_report(question, report.sections)
    # Only count a question against the AI limits if there's something to send
    client, own_key = ai_client_for(request) if passages else (None, None)
    # The answer may name the report's year without quoting it
    years = {report.period_end[:4], report.filed[:4]}
    answer = answer_from(question, report.company.name, passages, client, years)
    return {
        "ticker": report.company.ticker,
        "company": report.company.name,
        "period_end": report.period_end,
        "url": report.url,
        **with_own_key_hint(answer, own_key),
    }


def load_report(ticker, request, wait_s=WAIT_S):
    """The report for a ticker, or the matching HTTP error."""
    if reports is None:
        raise HTTPException(status_code=404, detail="Company reports aren't switched on.")
    try:
        ticker = clean_ticker(ticker)
    except InvalidTicker as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    refusal = report_limiter.check(visitor_id(request))
    if refusal:
        raise HTTPException(status_code=429, detail=refusal)
    try:
        return reports.report(ticker, wait_s)
    except ReportNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from None
    except ReportNotReady as error:
        raise HTTPException(status_code=503, detail=str(error)) from None
    except ReportError as error:
        raise HTTPException(status_code=502, detail=str(error)) from None


def visitor_id(request):
    """The visitor's address, for rate limits."""
    return client_key(
        request.headers.get("x-forwarded-for"),
        request.client.host if request.client else None,
    )


# --- Connecting the visitor's own OpenRouter account ---
# The key lives only in a cookie that page scripts can't read (HttpOnly), and
# other sites can't make the browser send it with a question (SameSite=Lax).
# We never store or log it. openrouter_auth.py explains the steps.

def set_private_cookie(response, name, value, max_age):
    """Set a cookie only this API gets to see. HTTPS-only, except on localhost."""
    response.set_cookie(
        name,
        value,
        max_age=max_age,
        path="/api",
        httponly=True,
        secure=FRONTEND_URL.startswith("https://"),
        samesite="lax",
    )


def back_to_site(result):
    """Send the visitor to the dashboard, which reads ?openrouter=connected or failed."""
    response = RedirectResponse(f"{FRONTEND_URL}/?openrouter={result}", status_code=303)
    response.headers["Cache-Control"] = "no-store"
    response.delete_cookie(LOGIN_COOKIE, path="/api")
    return response


def require_connecting():
    """404 unless FRONTEND_URL is set, because the visitor couldn't be sent back."""
    if FRONTEND_URL is None:
        raise HTTPException(status_code=404, detail="Connecting OpenRouter isn't switched on.")


@app.get("/openrouter/status")
def openrouter_status(request: Request):
    """Whether visitors can connect OpenRouter, and whether this one has."""
    connected = FRONTEND_URL is not None and clean_key(request.cookies.get(KEY_COOKIE)) is not None
    return JSONResponse(
        {"available": FRONTEND_URL is not None, "connected": connected},
        headers={"Cache-Control": "no-store"},
    )


@app.get("/openrouter/connect")
def openrouter_connect():
    """Start connecting: remember the login in a cookie and go to OpenRouter's approval page."""
    require_connecting()
    login = new_login()
    response = RedirectResponse(authorize_url(login, FRONTEND_URL), status_code=303)
    response.headers["Cache-Control"] = "no-store"
    set_private_cookie(response, LOGIN_COOKIE, login.to_cookie(), LOGIN_MAX_AGE)
    return response


@app.get("/openrouter/callback")
def openrouter_callback(request: Request, code: str = Query(""), state: str = Query("")):
    """OpenRouter sends the visitor here after they approve (or cancel)."""
    require_connecting()
    login = login_from_cookie(request.cookies.get(LOGIN_COOKIE), state)
    if login is None or not code or own_key_limiter.check(visitor_id(request)):
        return back_to_site("failed")
    try:
        key = clean_key(exchange_code(code, login.verifier))
    except LLMError as error:
        logger.warning("Connecting OpenRouter failed: %s", error)
        key = None
    if key is None:
        return back_to_site("failed")
    response = back_to_site("connected")
    set_private_cookie(response, KEY_COOKIE, key, KEY_MAX_AGE)
    return response


@app.post("/openrouter/disconnect")
def openrouter_disconnect():
    """Forget the visitor's key. The key itself can be deleted on OpenRouter's site."""
    response = JSONResponse({"connected": False})
    response.delete_cookie(KEY_COOKIE, path="/api")
    return response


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
