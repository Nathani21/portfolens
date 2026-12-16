import json
from datetime import date

import pytest
from fastapi.testclient import TestClient

import main
from prices import FakePrices, PriceError, PriceService
from rate_limit import RateLimiter


@pytest.fixture
def client(monkeypatch):
    """A client whose prices always come from demo data, even if API keys are set."""
    demo = FakePrices(today=lambda: date(2026, 11, 27))
    monkeypatch.setattr(main, "prices", PriceService(demo, demo))
    monkeypatch.setattr(main, "PRICE_MODE", "demo")
    monkeypatch.setattr(main, "planner", None)
    monkeypatch.setattr(main, "AI_LAYOUT", "plan")  # even if backend/.env says a2ui
    monkeypatch.setattr(main, "limiter", RateLimiter())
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

    def generate(self, prompt, schema):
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
