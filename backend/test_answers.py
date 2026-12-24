import json

import pytest

from answers import UNUSABLE_LAYOUT, answer_question
from portfolio import Holding, Quote, portfolio_summary
from ui_builders import binding_paths, check_components, layout_data_model

HOLDINGS = [Holding("AAPL", 10, 150), Holding("MSFT", 6, 250)]
QUOTES = {"AAPL": Quote(price=200, prev_close=190), "MSFT": Quote(price=400, prev_close=410)}
SUMMARY = portfolio_summary(HOLDINGS, QUOTES)
HISTORY = {"AAPL": [190.0, 200.0]}


class FakeClient:
    """Returns the same reply to every prompt and remembers the prompts and schemas it was given."""

    def __init__(self, reply):
        self.reply = reply
        self.schemas = []
        self.prompts = []

    def generate(self, prompt, schema):
        self.schemas.append(schema)
        self.prompts.append(prompt)
        return self.reply


LAYOUT_REPLY = json.dumps(
    {
        "title": "Apple today",
        "summary": "Apple rose while Microsoft slipped.",
        "components": [
            {"id": "content", "component": "Column", "children": ["kpis"]},
            {"id": "kpis", "component": "Row", "children": ["aapl_value", "msft_value"]},
            {"id": "aapl_value", "component": "StatCard", "label": "Apple",
             "value": {"@path": "/stocks/AAPL/value"}, "detail": {"@path": "/stocks/AAPL/day"},
             "trend": {"@path": "/stocks/AAPL/day_trend"}, "weight": 1},
            {"id": "msft_value", "component": "StatCard", "label": "Microsoft",
             "value": {"@path": "/stocks/MSFT/value"}, "detail": {"@path": "/stocks/MSFT/day"},
             "trend": {"@path": "/stocks/MSFT/day_trend"}, "weight": 1},
        ],
    }
)
PLAN_REPLY = json.dumps({"title": "Movers", "summary": "", "sections": [{"kind": "movers", "limit": 1}]})


def surface(result):
    return result["messages"][0]["createSurface"]


def ask(client, layout):
    return answer_question("How is Apple?", SUMMARY, "demo", HISTORY, client, layout)


def test_a2ui_layout_is_drawn_inside_our_wrapper():
    result = ask(FakeClient(LAYOUT_REPLY), "a2ui")
    assert result["fallback"] is False and result["reason"] is None
    components = surface(result)["components"]
    check_components(components)
    assert components[0]["children"] == ["answer_card", "mode_badge", "content", "missing"]
    assert {c["id"] for c in components} >= {"aapl_value", "msft_value", "kpis"}


def test_a2ui_data_model_holds_the_answer_and_every_number():
    model = surface(ask(FakeClient(LAYOUT_REPLY), "a2ui"))["dataModel"]
    assert model["answer"] == {"title": "Apple today", "summary": "Apple rose while Microsoft slipped."}
    assert model["stocks"]["AAPL"]["value"] == "$2,000.00"
    assert model["stocks"]["MSFT"]["day_trend"] == "down"
    assert model["stocks"]["AAPL"]["sparkline"] == "190.00,200.00"


def test_a2ui_mode_sends_the_layout_schema():
    client = FakeClient(LAYOUT_REPLY)
    ask(client, "a2ui")
    assert "components" in client.schemas[0]["properties"]


def test_plan_mode_is_unchanged():
    client = FakeClient(PLAN_REPLY)
    result = ask(client, "plan")
    assert result["fallback"] is False
    assert "sections" in client.schemas[0]["properties"]
    assert "movers" in surface(result)["dataModel"]["sections"]


def test_a2ui_with_bad_layout_falls_back_to_the_full_dashboard():
    result = ask(FakeClient(json.dumps({"title": "x", "summary": "", "components": [{"id": "content", "component": "Button"}]})), "a2ui")
    assert result["fallback"] is True
    assert result["reason"] == UNUSABLE_LAYOUT
    assert "kpi_row" in surface(result)["components"][0]["children"]


def test_a2ui_layout_failing_the_final_check_falls_back(caplog):
    """weight is only allowed in a Row or Column; only check_components knows a Card isn't one."""
    reply = json.dumps(
        {
            "title": "Apple",
            "summary": "",
            "components": [
                {"id": "content", "component": "Card", "child": "inner"},
                {"id": "inner", "component": "Text", "text": {"@path": "/totals/value"}, "weight": 1},
            ],
        }
    )
    with caplog.at_level("WARNING", logger="answers"):
        result = ask(FakeClient(reply), "a2ui")
    assert result["fallback"] is True
    assert result["reason"] == UNUSABLE_LAYOUT
    assert "weight" in caplog.text


def test_a2ui_without_ai_says_its_off():
    result = ask(None, "a2ui")
    assert result["fallback"] is True
    assert "switched on" in result["reason"]


@pytest.mark.parametrize("layout, reply", [("plan", PLAN_REPLY), ("a2ui", LAYOUT_REPLY)])
@pytest.mark.parametrize("mode", ["live", "own"])
def test_live_prices_never_reach_the_ai(layout, reply, mode):
    """Price licences cover the key owner's own use, so nothing worked out from them is sent."""
    client = FakeClient(reply)
    result = answer_question("How is Apple?", SUMMARY, mode, HISTORY, client, layout)
    prompt = client.prompts[0]
    assert "- AAPL: share of the portfolio unknown, today's change unknown" in prompt
    assert "Never say or guess" in prompt
    for figure in ("45.5", "54.5", "5.26", "2.44", "2,000", "2,400"):  # shares, changes, values
        assert figure not in prompt
    # MSFT is the larger holding; A to Z order doesn't show that
    assert prompt.index("- AAPL:") < prompt.index("- MSFT:")
    assert result["fallback"] is False  # the visitor's own screen still works


def test_demo_prices_are_sent_to_the_ai():
    client = FakeClient(PLAN_REPLY)
    ask(client, "plan")
    assert "- MSFT: 54.5% of the portfolio, today -2.44%" in client.prompts[0]
    assert "Never say or guess" not in client.prompts[0]


def test_binding_paths_cover_totals_and_each_holding():
    paths = binding_paths(layout_data_model(SUMMARY, "demo", {}, "", ""))
    assert "/totals/value" in paths and "/totals/pnl_trend" in paths
    assert "/stocks/AAPL/value" in paths and "/stocks/MSFT/sparkline" in paths
    assert not any(p.startswith("/answer") for p in paths)
    assert "/stocks/TSLA/value" not in paths