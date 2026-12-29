import json
from datetime import date

import pytest
from fastapi.testclient import TestClient

import main
from edgar import Company, Report, ReportError, ReportNotFound, ReportNotReady
from filings import Section
from key_figures import KeyFigure, YearValue
from llm import LLMError
from openrouter_auth import Login, challenge_for
from prices import FakePrices, PriceError, PriceService
from rate_limit import RateLimiter
from report_answers import ANSWER_SECONDS


@pytest.fixture
def client(monkeypatch):
    """A client whose prices always come from demo data, even if API keys are set."""
    demo = FakePrices(today=lambda: date(2026, 11, 27))
    monkeypatch.setattr(main, "prices", PriceService(demo, demo))
    monkeypatch.setattr(main, "PRICE_MODE", "demo")
    monkeypatch.setattr(main, "planner", None)
    monkeypatch.setattr(main, "AI_LAYOUT", "plan")  # even if backend/.env says a2ui
    monkeypatch.setattr(main, "limiter", RateLimiter())
    monkeypatch.setattr(main, "own_key_limiter", RateLimiter(main.OWN_KEY_LIMITS))
    monkeypatch.setattr(main, "FRONTEND_URL", None)  # even if backend/.env sets it
    return TestClient(main.app)


def test_health(client):
    assert client.get("/health").json() == {"status": "ok", "prices": "demo", "ai": "off"}


def test_quotes(client):
    response = client.get("/quotes", params={"tickers": "aapl,MSFT"})
    assert response.status_code == 200
    body = response.json()
    assert body["mode"] == "demo"
    assert body["quotes"]["AAPL"] == pytest.approx({"price": 231.5, "prev_close": 228.9})
    assert list(body["quotes"]) == ["AAPL", "MSFT"]
    assert body["errors"] == {}


def test_quotes_unknown_ticker_is_reported_not_fatal(client):
    body = client.get("/quotes", params={"tickers": "AAPL,TSLA"}).json()
    assert list(body["quotes"]) == ["AAPL"]
    assert "TSLA" in body["errors"]


def test_quotes_bad_ticker(client):
    response = client.get("/quotes", params={"tickers": "AAPL,../x"})
    assert response.status_code == 400
    assert "isn't a valid ticker" in response.json()["detail"]


def test_quotes_needs_tickers(client):
    assert client.get("/quotes").status_code == 422


def test_history(client):
    response = client.get("/history/aapl", params={"days": 14})
    assert response.status_code == 200
    body = response.json()
    assert body["ticker"] == "AAPL"
    assert len(body["bars"]) == 10
    assert body["bars"][-1]["date"] == "2026-11-26"
    assert body["bars"][-1]["close"] == pytest.approx(228.9)


def test_history_unknown_ticker(client):
    assert client.get("/history/TSLA").status_code == 404


def test_history_bad_ticker(client):
    assert client.get("/history/1ABC").status_code == 400


@pytest.mark.parametrize("days", [4, 366])
def test_history_days_out_of_range(client, days):
    assert client.get("/history/AAPL", params={"days": days}).status_code == 422


def test_history_provider_failure(client, monkeypatch):
    class Broken:
        """A history source that always fails like a busy provider."""

        def history(self, ticker, days):
            """Always raise PriceError."""
            raise PriceError("The price service is busy. Try again in a minute.")

    monkeypatch.setattr(main, "prices", PriceService(FakePrices(), Broken()))
    response = client.get("/history/AAPL")
    assert response.status_code == 502
    assert "busy" in response.json()["detail"]


def test_dashboard(client):
    response = client.get("/dashboard")
    assert response.status_code == 200
    messages = response.json()["messages"]
    assert len(messages) == 1
    surface = messages[0]["createSurface"]
    assert messages[0]["version"] == "1.0"
    assert surface["surfaceId"] == "portfolio_dashboard"
    model = surface["dataModel"]
    assert model["totals"]["value"] == "$12,198.70"
    assert model["mode_note"].startswith("Demo prices")
    assert len(model["positions"]) == 5
    assert model["missing_note"] == ""
    sparklines = [p["sparkline"] for p in model["positions"]]
    assert all(sparklines)  # demo history for every holding
    assert all(s.count(",") >= 10 for s in sparklines)


def test_dashboard_skips_failing_history(client, monkeypatch):
    class Broken:
        """A history source that always fails."""

        def history(self, ticker, days):
            """Always raise PriceError."""
            raise PriceError("The price service is busy. Try again in a minute.")

    monkeypatch.setattr(main, "prices", PriceService(FakePrices(), Broken()))
    response = client.get("/dashboard")
    assert response.status_code == 200
    model = response.json()["messages"][0]["createSurface"]["dataModel"]
    assert all(p["sparkline"] == "" for p in model["positions"])


class FakePlanner:
    """Answers every question with the same plan."""

    def __init__(self, reply):
        """`reply` is the JSON text generate() returns."""
        self.reply = reply

    def generate(self, prompt, schema=None, max_seconds=None):
        """Return the fixed reply."""
        return self.reply


def test_ask_with_ai_plan(client, monkeypatch):
    reply = json.dumps(
        {"title": "Movers", "summary": "Some moved.", "sections": [{"kind": "movers", "limit": 2}]}
    )
    monkeypatch.setattr(main, "planner", FakePlanner(reply))
    response = client.post("/ask", json={"question": "What moved today?"})
    assert response.status_code == 200
    body = response.json()
    assert body["fallback"] is False
    assert body["reason"] is None
    surface = body["messages"][0]["createSurface"]
    assert surface["surfaceId"] == "portfolio_answer"
    assert len(surface["dataModel"]["sections"]["movers"]) == 2


def test_ask_with_ai_layout(client, monkeypatch):
    reply = json.dumps(
        {
            "title": "Apple",
            "summary": "Apple moved.",
            "components": [
                {"id": "content", "component": "Column", "children": ["apple"]},
                {"id": "apple", "component": "Text", "text": {"@path": "/stocks/AAPL/value"}},
            ],
        }
    )
    monkeypatch.setattr(main, "planner", FakePlanner(reply))
    monkeypatch.setattr(main, "AI_LAYOUT", "a2ui")
    body = client.post("/ask", json={"question": "How is Apple?"}).json()
    assert body["fallback"] is False
    surface = body["messages"][0]["createSurface"]
    assert surface["components"][0]["children"] == ["answer_card", "mode_badge", "content", "missing"]
    assert surface["dataModel"]["stocks"]["AAPL"]["ticker"] == "AAPL"


def test_ask_without_ai_falls_back(client):
    body = client.post("/ask", json={"question": "What moved today?"}).json()
    assert body["fallback"] is True
    assert "switched on" in body["reason"]
    root = body["messages"][0]["createSurface"]["components"][0]
    assert root["children"] == [
        "answer_card",
        "mode_badge",
        "kpi_row",
        "holdings_title",
        "holdings_header",
        "holdings",
        "missing",
    ]


def test_ask_with_bad_ai_reply_falls_back(client, monkeypatch):
    monkeypatch.setattr(main, "planner", FakePlanner("not json"))
    body = client.post("/ask", json={"question": "What moved today?"}).json()
    assert body["fallback"] is True
    assert "valid JSON" in body["reason"]


@pytest.mark.parametrize("payload, status", [({"question": "   "}, 400), ({"question": "x" * 301}, 400), ({}, 422)])
def test_ask_rejects_bad_questions(client, payload, status):
    assert client.post("/ask", json=payload).status_code == status


def test_dashboard_update_is_one_data_model_message(client):
    response = client.get("/dashboard/update")
    assert response.status_code == 200
    messages = response.json()["messages"]
    assert len(messages) == 1
    assert messages[0]["version"] == "1.0"
    update = messages[0]["updateDataModel"]
    assert update["surfaceId"] == "portfolio_dashboard"
    assert update["path"] == "/"


def test_dashboard_update_matches_the_drawn_dashboard(client):
    """The update must fit the layout already on screen: same data model shape and values."""
    drawn = client.get("/dashboard").json()["messages"][0]["createSurface"]["dataModel"]
    update = client.get("/dashboard/update").json()["messages"][0]["updateDataModel"]["value"]
    assert update == drawn


# --- the visitor's own holdings (sent by the browser, never stored) ---

MINE = [{"ticker": "AAPL", "shares": 2, "avg_cost": 100}, {"ticker": "TSLA", "shares": 1, "avg_cost": 200}]


def model_of(response):
    """The data model of a createSurface response."""
    return response.json()["messages"][0]["createSurface"]["dataModel"]


def test_post_dashboard_uses_the_visitors_holdings(client):
    response = client.post("/dashboard", json={"holdings": MINE})
    assert response.status_code == 200
    model = model_of(response)
    assert [p["ticker"] for p in model["positions"]] == ["AAPL"]
    assert model["totals"]["value"] == "$463.00"  # 2 x demo price 231.50
    assert model["missing_note"].startswith("No demo price for TSLA.")


def test_post_dashboard_without_holdings_is_the_demo(client):
    assert model_of(client.post("/dashboard", json={})) == model_of(client.get("/dashboard"))


def test_post_dashboard_update_matches_post_dashboard(client):
    drawn = model_of(client.post("/dashboard", json={"holdings": MINE}))
    update = client.post("/dashboard/update", json={"holdings": MINE}).json()
    assert update["messages"][0]["updateDataModel"]["value"] == drawn


@pytest.mark.parametrize(
    "holdings, message",
    [
        ([{"ticker": "<b>", "shares": 1, "avg_cost": 1}], "valid ticker"),
        ([{"ticker": "AAPL", "shares": 0, "avg_cost": 1}], "more than 0"),
        ([], "non-empty"),
    ],
)
def test_bad_holdings_are_a_400_with_a_message(client, holdings, message):
    for path in ("/dashboard", "/dashboard/update"):
        response = client.post(path, json={"holdings": holdings})
        assert response.status_code == 400
        assert message in response.json()["detail"]


def test_too_many_holdings_are_refused_before_parsing(client):
    holdings = [{"ticker": "AAPL", "shares": 1, "avg_cost": 1}] * 51
    assert client.post("/dashboard", json={"holdings": holdings}).status_code == 422


def test_ask_uses_the_visitors_holdings(client):
    body = client.post("/ask", json={"question": "How am I doing?", "holdings": MINE}).json()
    model = body["messages"][0]["createSurface"]["dataModel"]
    assert [p["ticker"] for p in model["positions"]] == ["AAPL"]


def test_bad_holdings_dont_use_up_a_question(client, monkeypatch):
    monkeypatch.setattr(main, "planner", FakePlanner(PLAN_REPLY))
    monkeypatch.setattr(main, "limiter", RateLimiter({"per_client_per_minute": 1}))
    visitor = {"X-Forwarded-For": "203.0.113.9"}
    bad = {"question": "What moved?", "holdings": [{"ticker": "AAPL", "shares": -1, "avg_cost": 1}]}
    assert client.post("/ask", json=bad, headers=visitor).status_code == 400
    assert client.post("/ask", json={"question": "What moved?"}, headers=visitor).status_code == 200



def test_refused_questions_fetch_no_prices(client, monkeypatch):
    """Holdings are checked before the rate limit, but prices are only fetched after it."""
    real = main.prices
    calls = []

    class CountingPrices:
        def quotes(self, tickers):
            calls.append("quotes")
            return real.quotes(tickers)

        def history(self, ticker, days):
            return real.history(ticker, days)

    monkeypatch.setattr(main, "prices", CountingPrices())
    monkeypatch.setattr(main, "planner", FakePlanner(PLAN_REPLY))
    monkeypatch.setattr(main, "limiter", RateLimiter({"per_client_per_minute": 1}))
    visitor = {"X-Forwarded-For": "203.0.113.10"}
    assert client.post("/ask", json={"question": "What moved?"}, headers=visitor).status_code == 200
    assert client.post("/ask", json={"question": "What moved?"}, headers=visitor).status_code == 429
    assert calls == ["quotes"]  # only the allowed question


@pytest.mark.parametrize("shares", [10**400, 1e308])
def test_huge_numbers_are_a_400_not_a_500(client, shares):
    holdings = [{"ticker": "AAPL", "shares": shares, "avg_cost": 1}]
    assert client.post("/dashboard", json={"holdings": holdings}).status_code == 400


PLAN_REPLY = json.dumps({"title": "Movers", "summary": "", "sections": [{"kind": "movers"}]})


def test_ask_is_rate_limited_per_visitor(client, monkeypatch):
    monkeypatch.setattr(main, "planner", FakePlanner(PLAN_REPLY))
    monkeypatch.setattr(main, "limiter", RateLimiter({"per_client_per_minute": 2}))
    visitor = {"X-Forwarded-For": "203.0.113.7"}
    for _ in range(2):
        assert client.post("/ask", json={"question": "What moved?"}, headers=visitor).status_code == 200
    response = client.post("/ask", json={"question": "What moved?"}, headers=visitor)
    assert response.status_code == 429
    assert "Try again in a minute" in response.json()["detail"]
    # someone else can still ask
    other = {"X-Forwarded-For": "198.51.100.4"}
    assert client.post("/ask", json={"question": "What moved?"}, headers=other).status_code == 200


def test_ask_global_limit_stops_faked_ips(client, monkeypatch):
    """Each request claims a new IP, but the shared budget still runs out."""
    monkeypatch.setattr(main, "planner", FakePlanner(PLAN_REPLY))
    monkeypatch.setattr(main, "limiter", RateLimiter({"global_per_day": 3}))
    statuses = [
        client.post("/ask", json={"question": "q"}, headers={"X-Forwarded-For": f"10.0.0.{n}"}).status_code
        for n in range(5)
    ]
    assert statuses == [200, 200, 200, 429, 429]


def test_ask_without_ai_is_not_rate_limited(client, monkeypatch):
    monkeypatch.setattr(main, "limiter", RateLimiter({"per_client_per_minute": 1}))
    for _ in range(3):
        assert client.post("/ask", json={"question": "q"}).status_code == 200


def test_bad_questions_are_not_counted(client, monkeypatch):
    monkeypatch.setattr(main, "planner", FakePlanner(PLAN_REPLY))
    monkeypatch.setattr(main, "limiter", RateLimiter({"per_client_per_minute": 1}))
    assert client.post("/ask", json={"question": "  "}).status_code == 400
    assert client.post("/ask", json={"question": "What moved?"}).status_code == 200


# --- connecting the visitor's own OpenRouter account ---

SITE = "https://portfolens.example"
OWN_KEY = "sk-or-v1-visitor"
OWN_KEY_HEADER = {"Cookie": f"portfolens_openrouter_key={OWN_KEY}"}
LOGIN = Login("the-state", "the-verifier")
LOGIN_HEADER = {"Cookie": f"portfolens_openrouter_login={LOGIN.to_cookie()}"}


@pytest.fixture
def site(client, monkeypatch):
    """A client with connecting switched on, that shows redirects instead of following them."""
    monkeypatch.setattr(main, "FRONTEND_URL", SITE)
    client.follow_redirects = False
    return client


def cookies_set(response):
    """Each Set-Cookie header, by cookie name."""
    return {line.split("=", 1)[0]: line for line in response.headers.get_list("set-cookie")}


def test_connecting_is_off_without_a_frontend_url(client):
    assert client.get("/openrouter/status").json() == {"available": False, "connected": False}
    assert client.get("/openrouter/connect").status_code == 404
    assert client.get("/openrouter/callback").status_code == 404


def test_status_says_whether_the_visitor_is_connected(site):
    assert site.get("/openrouter/status").json() == {"available": True, "connected": False}
    response = site.get("/openrouter/status", headers=OWN_KEY_HEADER)
    assert response.json() == {"available": True, "connected": True}
    assert response.headers["cache-control"] == "no-store"
    assert OWN_KEY not in response.text


def test_connect_goes_to_openrouter_and_hides_the_verifier(site):
    response = site.get("/openrouter/connect")
    assert response.status_code == 303
    url = response.headers["location"]
    cookie = cookies_set(response)["portfolens_openrouter_login"]
    state, verifier = cookie.split(";")[0].split("=", 1)[1].split(".")
    assert url.startswith("https://openrouter.ai/auth?")
    assert f"state={state}" in url
    assert f"code_challenge={challenge_for(verifier)}" in url
    assert verifier not in url
    for part in ("HttpOnly", "Secure", "SameSite=lax", "Path=/api", "Max-Age=600"):
        assert part in cookie


def test_callback_saves_the_key_in_a_private_cookie(site, monkeypatch):
    calls = []

    def exchange(code, verifier):
        """Record the call and return a key."""
        calls.append((code, verifier))
        return OWN_KEY

    monkeypatch.setattr(main, "exchange_code", exchange)
    response = site.get("/openrouter/callback?code=abc&state=the-state", headers=LOGIN_HEADER)
    assert calls == [("abc", "the-verifier")]
    assert response.status_code == 303
    assert response.headers["location"] == f"{SITE}/?openrouter=connected"
    cookies = cookies_set(response)
    assert cookies["portfolens_openrouter_key"].startswith(f"portfolens_openrouter_key={OWN_KEY};")
    for part in ("HttpOnly", "Secure", "SameSite=lax", "Path=/api"):
        assert part in cookies["portfolens_openrouter_key"]
    assert "Max-Age=0" in cookies["portfolens_openrouter_login"]


@pytest.mark.parametrize(
    "query, headers",
    [
        ("code=abc&state=someone-elses", LOGIN_HEADER),
        ("code=abc", LOGIN_HEADER),
        ("state=the-state", LOGIN_HEADER),  # the visitor cancelled
        ("code=abc&state=the-state", {}),
    ],
)
def test_callback_refuses_a_reply_it_didnt_ask_for(site, monkeypatch, query, headers):
    monkeypatch.setattr(main, "exchange_code", lambda *args: pytest.fail("must not be called"))
    response = site.get(f"/openrouter/callback?{query}", headers=headers)
    assert response.headers["location"] == f"{SITE}/?openrouter=failed"
    assert "portfolens_openrouter_key" not in cookies_set(response)


@pytest.mark.parametrize("result", [LLMError("HTTP 403: Invalid code"), None, "bad key; Path=/"])
def test_callback_when_openrouter_gives_no_usable_key(site, monkeypatch, result):
    def exchange(code, verifier):
        """Fail, or return something that isn't a key."""
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(main, "exchange_code", exchange)
    response = site.get("/openrouter/callback?code=abc&state=the-state", headers=LOGIN_HEADER)
    assert response.headers["location"] == f"{SITE}/?openrouter=failed"
    assert "portfolens_openrouter_key" not in cookies_set(response)


def test_disconnect_deletes_the_cookie(site):
    response = site.post("/openrouter/disconnect")
    assert response.json() == {"connected": False}
    assert "Max-Age=0" in cookies_set(response)["portfolens_openrouter_key"]


def test_ask_uses_the_visitors_key_and_not_our_budget(site, monkeypatch):
    keys = []

    def client_for(key):
        """Record the key and return a planner that works."""
        keys.append(key)
        return FakePlanner(PLAN_REPLY)

    monkeypatch.setattr(main, "visitor_client", client_for)
    monkeypatch.setattr(main, "limiter", RateLimiter({"global_per_day": 1}))
    for _ in range(3):  # more than our own budget allows
        response = site.post("/ask", json={"question": "What moved?"}, headers=OWN_KEY_HEADER)
        assert response.status_code == 200
        assert response.json()["fallback"] is False
    assert keys == [OWN_KEY] * 3


def test_ask_with_own_key_is_still_limited(site, monkeypatch):
    monkeypatch.setattr(main, "visitor_client", lambda key: FakePlanner(PLAN_REPLY))
    monkeypatch.setattr(main, "own_key_limiter", RateLimiter({"per_client_per_minute": 1}))
    statuses = [
        site.post("/ask", json={"question": "q"}, headers=OWN_KEY_HEADER).status_code for _ in range(2)
    ]
    assert statuses == [200, 429]


def test_ask_suggests_reconnecting_when_the_own_key_fails(site, monkeypatch):
    monkeypatch.setattr(main, "visitor_client", lambda key: FakePlanner("not json"))
    body = site.post("/ask", json={"question": "q"}, headers=OWN_KEY_HEADER).json()
    assert body["fallback"] is True
    assert "connect it again" in body["reason"]


def test_ask_ignores_a_cookie_that_isnt_a_key(site):
    headers = {"Cookie": "portfolens_openrouter_key=nope"}
    body = site.post("/ask", json={"question": "q"}, headers=headers).json()
    assert "switched on" in body["reason"]  # no AI, as if there were no cookie


# --- company reports ---

REPORT = Report(
    Company("AAPL", "Apple Inc.", 320193),
    "2026-09-26",
    "2026-11-03",
    "https://www.sec.gov/Archives/edgar/data/320193/1/a.htm",
    [Section("1A", "Risk Factors", "Item 1A. Risk Factors\n" + "word " * 100)],
)


class FakeReports:
    """Returns REPORT, or raises `error`, and records the tickers asked for."""

    def __init__(self, error=None):
        """`error` is raised for every ticker if given."""
        self.error = error
        self.asked = []
        self.waits = []

    def report(self, ticker, wait_s):
        """The fixed report."""
        self.asked.append(ticker)
        self.waits.append(wait_s)
        if self.error:
            raise self.error
        return REPORT


def test_reports_are_off_without_a_contact_email(client, monkeypatch):
    monkeypatch.setattr(main, "reports", None)
    response = client.get("/reports/AAPL")
    assert response.status_code == 404
    assert "switched on" in response.json()["detail"]


def test_report_lists_its_sections(client, monkeypatch):
    fake = FakeReports()
    monkeypatch.setattr(main, "reports", fake)
    body = client.get("/reports/aapl").json()
    assert fake.asked == ["AAPL"]
    assert (body["company"], body["period_end"], body["filed"]) == ("Apple Inc.", "2026-09-26", "2026-11-03")
    section = body["sections"][0]
    assert (section["item"], section["title"], section["words"]) == ("1A", "Risk Factors", 104)
    assert len(section["preview"]) <= main.PREVIEW_LENGTH


@pytest.mark.parametrize(
    "error, status",
    [(ReportNotFound("No report."), 404), (ReportNotReady("Still reading."), 503), (ReportError("SEC down."), 502)],
)
def test_report_errors(client, monkeypatch, error, status):
    monkeypatch.setattr(main, "reports", FakeReports(error))
    response = client.get("/reports/AAPL")
    assert response.status_code == status
    assert response.json()["detail"] == str(error)


def test_a_bad_report_ticker_is_refused_first(client, monkeypatch):
    fake = FakeReports()
    monkeypatch.setattr(main, "reports", fake)
    assert client.get("/reports/not%20a%20ticker").status_code == 400
    assert fake.asked == []


def test_reports_are_rate_limited_with_their_own_message(client, monkeypatch):
    monkeypatch.setattr(main, "reports", FakeReports())
    monkeypatch.setattr(main, "report_limiter", RateLimiter({"per_client_per_minute": 1}, messages={"per_client_per_minute": "Reports: slow down."}))
    assert client.get("/reports/AAPL").status_code == 200
    response = client.get("/reports/AAPL")
    assert (response.status_code, response.json()["detail"]) == (429, "Reports: slow down.")


# --- questions about a report ---

RISK = "Our suppliers could fail at any time."
QA_REPORT = REPORT._replace(sections=[Section("1A", "Risk Factors", RISK)])
QA_REPLY = json.dumps({"found": True, "points": [{"quote": RISK, "sentence": "A supplier could fail."}]})


@pytest.fixture
def qa(client, monkeypatch):
    """A client with one readable report and a working AI; returns (client, fake reports)."""
    fake = FakeReports()
    monkeypatch.setattr(fake, "report", lambda ticker, wait_s: fake.waits.append(wait_s) or QA_REPORT)
    monkeypatch.setattr(main, "reports", fake)
    monkeypatch.setattr(main, "planner", FakePlanner(QA_REPLY))
    return client, fake


def ask_aapl(client, question="What are the supplier risks?", **kwargs):
    """POST a question about AAPL's report."""
    return client.post("/reports/AAPL/ask", json={"question": question}, **kwargs)


def test_ask_report(qa):
    client, fake = qa
    body = ask_aapl(client).json()
    assert body["answer"] == "A supplier could fail."
    assert body["quotes"] == [{"text": RISK, "section": "Risk Factors", "table": None}]
    assert (body["company"], body["period_end"], body["url"]) == ("Apple Inc.", "2026-09-26", REPORT.url)
    assert fake.waits == [main.REPORT_WAIT_S]


def test_waiting_for_the_report_and_the_ai_fits_in_the_proxys_time():
    assert main.REPORT_WAIT_S + ANSWER_SECONDS < 28  # leaves time for the search


@pytest.mark.parametrize("question, status", [("", 400), ("x" * 301, 400)])
def test_ask_report_checks_the_question_first(qa, question, status):
    client, fake = qa
    assert ask_aapl(client, question).status_code == status
    assert fake.waits == []


def test_a_report_that_isnt_ready_doesnt_use_up_a_question(client, monkeypatch):
    monkeypatch.setattr(main, "planner", FakePlanner(QA_REPLY))
    monkeypatch.setattr(main, "limiter", RateLimiter({"per_client_per_minute": 1}))
    monkeypatch.setattr(main, "reports", FakeReports(ReportNotReady("Still reading.")))
    assert [ask_aapl(client).status_code for _ in range(3)] == [503] * 3
    monkeypatch.setattr(main, "reports", FakeReports())
    assert ask_aapl(client, "Any risk?").status_code == 200


def test_report_questions_share_the_ai_limit(qa, monkeypatch):
    client, _ = qa
    monkeypatch.setattr(main, "limiter", RateLimiter({"per_client_per_minute": 1}))
    assert ask_aapl(client, "volcanoes?").json()["quotes"] == []  # nothing matches, so nothing is counted
    assert [ask_aapl(client).status_code for _ in range(2)] == [200, 429]


def test_ask_report_without_ai_shows_passages(qa, monkeypatch):
    client, _ = qa
    monkeypatch.setattr(main, "planner", None)
    body = ask_aapl(client).json()
    assert body["fallback"] is True
    assert body["quotes"][0]["text"] == RISK


def test_ask_report_with_the_visitors_own_key(qa, monkeypatch):
    client, _ = qa
    monkeypatch.setattr(main, "FRONTEND_URL", SITE)
    monkeypatch.setattr(main, "limiter", RateLimiter({"per_client_per_minute": 0}))  # ours is used up
    monkeypatch.setattr(main, "visitor_client", lambda key: FakePlanner("not json"))
    body = ask_aapl(client, headers=OWN_KEY_HEADER).json()
    assert body["fallback"] is True
    assert "connect it again" in body["reason"]


def test_ask_report_is_off_without_a_contact_email(client, monkeypatch):
    monkeypatch.setattr(main, "reports", None)
    assert ask_aapl(client).status_code == 404


def test_report_lists_its_key_figures(client, monkeypatch):
    fake = FakeReports()
    figure = KeyFigure("Revenue", "USD", (YearValue("2026-09-26", 478_834_000_000), YearValue("2025-09-27", 416_161_000_000)))
    monkeypatch.setattr(fake, "report", lambda ticker, wait_s: REPORT._replace(figures=(figure,)))
    monkeypatch.setattr(main, "reports", fake)
    assert client.get("/reports/AAPL").json()["figures"] == [
        {
            "name": "Revenue",
            "unit": "USD",
            "years": [
                {"period_end": "2026-09-26", "value": 478_834_000_000},
                {"period_end": "2025-09-27", "value": 416_161_000_000},
            ],
        }
    ]
