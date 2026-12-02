import json
from datetime import date

import pytest
from fastapi.testclient import TestClient

import main
from prices import FakePrices, PriceError, PriceService


@pytest.fixture
def client(monkeypatch):
    """A client whose prices always come from demo data, even if API keys are set."""
    demo = FakePrices(today=lambda: date(2026, 11, 27))
    monkeypatch.setattr(main, "prices", PriceService(demo, demo))
    monkeypatch.setattr(main, "PRICE_MODE", "demo")
    monkeypatch.setattr(main, "planner", None)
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


def test_ask_without_ai_falls_back(client):
    body = client.post("/ask", json={"question": "What moved today?"}).json()
    assert body["fallback"] is True
    assert "switched on" in body["reason"]
    root = body["messages"][0]["createSurface"]["components"][0]
    assert root["children"] == ["answer_header", "kpi_row", "holdings_title", "holdings", "missing"]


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
