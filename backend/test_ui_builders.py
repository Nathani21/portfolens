import json

import pytest

from portfolio import Holding, Quote, portfolio_summary
from ui_builders import (
    ANSWER_SURFACE_ID,
    PORTFOLENS_CATALOG_ID,
    answer_components,
    answer_data_model,
    check_components,
    create_answer_messages,
    create_dashboard_messages,
    dashboard_components,
    dashboard_data_model,
    format_abs_pct,
    format_change,
    format_count,
    format_money,
    format_pct,
    format_shares,
    format_sparkline,
    format_weight,
    history_trend,
    trend,
    update_dashboard_message,
)

HOLDINGS = [Holding("AAPL", 10, 150), Holding("MSFT", 6, 250), Holding("TSLA", 1, 200)]
QUOTES = {
    "AAPL": Quote(price=200, prev_close=190),
    "MSFT": Quote(price=400, prev_close=410),
}
SUMMARY = portfolio_summary(HOLDINGS, QUOTES)


def component_by_id(components):
    """Map id -> component, for easy lookups in tests."""
    return {c["id"]: c for c in components}


def bound_paths(components):
    """Every {"@path": ...} used in the components."""
    paths = []
    for component in components:
        for value in component.values():
            if isinstance(value, dict) and "@path" in value:
                paths.append(value["@path"])
    return paths


def resolve(data, pointer):
    """Follow a JSON Pointer like /totals/value through nested dicts."""
    for part in pointer.strip("/").split("/"):
        data = data[part]
    return data


# --- formatting ---

@pytest.mark.parametrize(
    "amount, expected",
    [(1234.5, "$1,234.50"), (0, "$0.00"), (-60, "-$60.00"), (1_000_000, "$1,000,000.00")],
)
def test_format_money(amount, expected):
    assert format_money(amount) == expected


@pytest.mark.parametrize("pct, expected", [(2.5, "+2.50%"), (-2.439, "-2.44%"), (0, "+0.00%"), (None, "—")])
def test_format_pct(pct, expected):
    assert format_pct(pct) == expected


def test_format_change():
    assert format_change(40, 40 / 4360 * 100) == "+$40.00 (+0.92%)"
    assert format_change(-60, -2.439) == "-$60.00 (-2.44%)"


@pytest.mark.parametrize("shares, expected", [(10.0, "10 shares"), (1.0, "1 share"), (1.5, "1.5 shares")])
def test_format_shares(shares, expected):
    assert format_shares(shares) == expected


@pytest.mark.parametrize("amount, expected", [(0.01, "up"), (-0.01, "down"), (0, "flat")])
def test_trend(amount, expected):
    assert trend(amount) == expected


@pytest.mark.parametrize("pct, expected", [(2.5, "2.50%"), (-2.439, "2.44%"), (None, "—")])
def test_format_abs_pct(pct, expected):
    assert format_abs_pct(pct) == expected


@pytest.mark.parametrize("count, expected", [(1, "1 holding"), (5, "5 holdings"), (0, "0 holdings")])
def test_format_count(count, expected):
    assert format_count(count) == expected


def test_mode_is_demo_or_live():
    assert dashboard_data_model(SUMMARY, "live")["mode"] == "live"
    assert dashboard_data_model(SUMMARY, "anything else")["mode"] == "demo"


@pytest.mark.parametrize("pct, expected", [(54.5454, "54.55% of portfolio"), (None, "—")])
def test_format_weight(pct, expected):
    assert format_weight(pct) == expected


def test_format_sparkline():
    assert format_sparkline([228.1, 229.456]) == "228.10,229.46"
    assert format_sparkline([]) == ""


@pytest.mark.parametrize(
    "closes, expected",
    [([1, 2], "up"), ([2, 1], "down"), ([2, 2], "flat"), ([5], "flat"), ([], "flat")],
)
def test_history_trend(closes, expected):
    assert history_trend(closes) == expected


# --- data model ---

def test_data_model_totals_and_positions():
    model = dashboard_data_model(SUMMARY, "demo")
    assert model["mode"] == "demo"
    assert model["totals"] == {
        "value": "$4,400.00",
        "count": "2 holdings",
        "day_amount": "+$40.00",
        "day_detail": "0.92%",
        "pnl_amount": "+$1,400.00",
        "pnl_detail": "46.67% since purchase",
        "day": "+$40.00 (+0.92%)",
        "day_trend": "up",
        "pnl": "+$1,400.00 (+46.67%)",
        "pnl_trend": "up",
    }
    assert [p["ticker"] for p in model["positions"]] == ["MSFT", "AAPL"]
    assert model["positions"][0] == {
        "ticker": "MSFT",
        "shares": "6 shares",
        "value": "$2,400.00",
        "day": "-$60.00 (-2.44%)",
        "day_trend": "down",
        "weight": "54.55% of portfolio",
        "weight_pct": "54.55",
        "weight_short": "54.5%",
        "sparkline": "",
        "sparkline_trend": "flat",
    }


def test_data_model_notes():
    assert dashboard_data_model(SUMMARY, "demo")["mode_note"].startswith("Demo prices")
    assert dashboard_data_model(SUMMARY, "live")["mode_note"] == "Live prices"
    assert dashboard_data_model(SUMMARY, "demo")["missing_note"] == (
        "No demo price for TSLA. Demo prices cover AAPL, MSFT, NVDA, GOOGL and AMZN."
    )
    assert dashboard_data_model(SUMMARY, "live")["missing_note"] == "No price for TSLA"


def test_data_model_sparklines_from_history():
    model = dashboard_data_model(SUMMARY, "demo", history={"AAPL": [190.0, 195.5, 200.0]})
    by_ticker = {p["ticker"]: p for p in model["positions"]}
    assert by_ticker["AAPL"]["sparkline"] == "190.00,195.50,200.00"
    assert by_ticker["AAPL"]["sparkline_trend"] == "up"
    assert by_ticker["MSFT"]["sparkline"] == ""  # no history for MSFT


def test_data_model_no_missing():
    summary = portfolio_summary(HOLDINGS[:2], QUOTES)
    assert dashboard_data_model(summary, "demo")["missing_note"] == ""


def test_data_model_empty_portfolio():
    model = dashboard_data_model(portfolio_summary(HOLDINGS, {}), "demo")
    assert model["totals"]["value"] == "$0.00"
    assert model["totals"]["pnl"] == "+$0.00 (—)"
    assert model["positions"] == []


# --- components ---

def test_dashboard_components_pass_the_checks():
    check_components(dashboard_components())


def test_every_absolute_binding_exists_in_the_data_model():
    model = dashboard_data_model(SUMMARY, "demo")
    for path in bound_paths(dashboard_components()):
        if path.startswith("/"):
            resolve(model, path)  # raises KeyError if the path is wrong


def test_template_bindings_exist_on_each_position():
    model = dashboard_data_model(SUMMARY, "demo")
    relative = [p for p in bound_paths(dashboard_components()) if not p.startswith("/")]
    assert relative  # the template does bind to item fields
    for position in model["positions"]:
        for path in relative:
            assert path in position


def test_only_catalog_text_variants_are_used():
    """Regression: v1.0 Text allows only caption and body (no h1-h5)."""
    variants = {
        c.get("variant", "body") for c in dashboard_components() if c["component"] == "Text"
    }
    assert variants <= {"caption", "body"}


def test_layout_weight_only_on_the_stat_cards():
    """Regression: `weight` is flex-grow, not font weight; only the equal-width KPI cards use it."""
    weighted = [c["id"] for c in dashboard_components() if "weight" in c]
    assert weighted == ["stat_value", "stat_day", "stat_pnl"]
    assert all(c["weight"] == 1 for c in dashboard_components() if "weight" in c)


def test_section_titles_are_plain_text():
    """SectionTitle styles itself, so titles carry no Markdown."""
    by_id = component_by_id(dashboard_components())
    assert by_id["holdings_title"] == {"id": "holdings_title", "component": "SectionTitle", "text": "Holdings"}


def test_check_components_allows_weight_inside_row():
    check_components(
        [
            {"id": "root", "component": "Row", "children": ["a"]},
            {"id": "a", "component": "Text", "text": "x", "weight": 1},
        ]
    )


def test_kpi_cards_bind_amount_detail_and_trend():
    by_id = component_by_id(dashboard_components())
    assert by_id["stat_day"]["value"] == {"@path": "/totals/day_amount"}
    assert by_id["stat_day"]["trend"] == {"@path": "/totals/day_trend"}
    assert by_id["stat_value"]["trend"] == "flat"
    assert by_id["kpi_row"]["children"] == ["stat_value", "stat_day", "stat_pnl"]


def test_holding_rows_are_one_component_each():
    by_id = component_by_id(dashboard_components())
    row = by_id["position_row"]
    assert row["component"] == "HoldingRow"
    assert row["points"] == {"@path": "sparkline"}
    assert row["share"] == {"@path": "weight_short"}
    assert by_id["holdings"]["children"] == {"path": "/positions", "componentId": "position_row"}
    assert by_id["holdings_header"]["component"] == "HoldingsHeader"


def test_holdings_use_a_template_over_positions():
    holdings = component_by_id(dashboard_components())["holdings"]
    assert holdings["children"] == {"path": "/positions", "componentId": "position_row"}


# --- messages ---

def test_create_dashboard_messages():
    messages = create_dashboard_messages(SUMMARY, "demo")
    assert len(messages) == 1
    message = messages[0]
    assert message["version"] == "1.0"
    surface = message["createSurface"]
    assert surface["surfaceId"] == "portfolio_dashboard"
    assert surface["catalogId"] == PORTFOLENS_CATALOG_ID
    assert surface["dataModel"]["totals"]["value"] == "$4,400.00"
    assert set(message) == {"version", "createSurface"}  # exactly one message key


def test_messages_are_json_serialisable():
    json.dumps(create_dashboard_messages(SUMMARY, "live"))
    json.dumps(update_dashboard_message(SUMMARY, "live"))


def test_update_dashboard_message_replaces_whole_model():
    message = update_dashboard_message(SUMMARY, "live", surface_id="s1")
    update = message["updateDataModel"]
    assert message["version"] == "1.0"
    assert update["surfaceId"] == "s1"
    assert update["path"] == "/"
    assert update["value"] == dashboard_data_model(SUMMARY, "live")


# --- check_components ---

def valid():
    """A minimal valid component list."""
    return [
        {"id": "root", "component": "Column", "children": ["a"]},
        {"id": "a", "component": "Text", "text": "hi"},
    ]


def test_check_components_accepts_minimal():
    check_components(valid())


@pytest.mark.parametrize(
    "components, message",
    [
        ([], "non-empty list"),
        ("root", "non-empty list"),
        (["root"], "must be an object"),
        ([{"id": "a", "component": "Text", "text": "x"}], 'id "root"'),
        ([{"id": "user-card", "component": "Text", "text": "x"}], "Invalid component id"),
        ([{"id": "1abc", "component": "Text", "text": "x"}], "Invalid component id"),
        ([{"component": "Text", "text": "x"}], "Invalid component id"),
        (
            [{"id": "root", "component": "Text", "text": "x"}, {"id": "root", "component": "Text", "text": "y"}],
            "Duplicate component id: root",
        ),
        ([{"id": "root", "component": "Surface"}], "unknown component type 'Surface'"),
        ([{"id": "root", "component": []}], "unknown component type"),
        ([{"id": "root", "component": {"Text": {}}}], "unknown component type"),
        ([{"id": "root", "component": "Text", "text": "x", "variant": "h3"}], "variant 'h3' isn't allowed"),
        ([{"id": "root", "component": "Text", "text": "x", "variant": ["body"]}], "isn't allowed"),
        ([{"id": "root", "component": "Row", "children": [], "justify": "middle"}], "justify 'middle'"),
        ([{"id": "root", "component": "Column", "children": [], "align": "baseline"}], "align 'baseline'"),
        (
            [
                {"id": "root", "component": "Card", "child": "a"},
                {"id": "a", "component": "Text", "text": "x", "weight": 600},
            ],
            "weight is only allowed inside a Row or Column",
        ),
        ([{"id": "root", "component": "Column", "children": ["ghost"]}], "child 'ghost' doesn't exist"),
        ([{"id": "root", "component": "Card", "child": "ghost"}], "child 'ghost' doesn't exist"),
        ([{"id": "root", "component": "Column", "children": [{"x": 1}]}], "doesn't exist"),
        (
            [{"id": "root", "component": "Column", "children": {"componentId": "root"}}],
            "template needs a string path",
        ),
        (
            [{"id": "root", "component": "Column", "children": {"path": "/x", "componentId": "ghost"}}],
            "child 'ghost' doesn't exist",
        ),
    ],
)
def test_check_components_rejects(components, message):
    with pytest.raises(ValueError, match=message):
        check_components(components)


# --- answers (plans from the agent) ---

PLANS = {
    "fallback": {"title": "Portfolio", "summary": "", "sections": [{"kind": "kpis"}, {"kind": "holdings"}]},
    "movers": {"title": "Movers", "summary": "Two stood out.", "sections": [{"kind": "movers", "limit": 1}]},
    "focus": {"title": "Apple", "summary": "", "sections": [{"kind": "focus", "tickers": ["AAPL"]}]},
    "everything": {
        "title": "All",
        "summary": "Everything.",
        "sections": [
            {"kind": "kpis"},
            {"kind": "movers", "limit": 2},
            {"kind": "focus", "tickers": ["MSFT", "AAPL"]},
            {"kind": "holdings"},
        ],
    },
}


@pytest.mark.parametrize("name", list(PLANS))
def test_answer_components_pass_checks_and_bindings_exist(name):
    plan = PLANS[name]
    components = answer_components(plan)
    check_components(components)
    model = answer_data_model(SUMMARY, "demo", {}, plan)
    by_id = component_by_id(components)
    for path in bound_paths(components):
        if path.startswith("/"):
            resolve(model, path)
    # every template list exists in the data model and its rows have the row fields
    for component in components:
        children = component.get("children")
        if isinstance(children, dict):
            items = resolve(model, children["path"])
            assert children["componentId"] in by_id
            for item in items:
                assert {"ticker", "value", "day", "day_trend", "sparkline"} <= set(item)


def test_answer_sections_appear_in_plan_order():
    root = component_by_id(answer_components(PLANS["everything"]))["root"]
    assert root["children"] == [
        "answer_card",
        "mode_badge",
        "kpi_row",
        "movers_title",
        "movers_header",
        "movers",
        "focus_title",
        "focus_header",
        "focus",
        "holdings_title",
        "holdings_header",
        "holdings",
        "missing",
    ]


def test_movers_are_sorted_by_size_of_move_by_our_code():
    model = answer_data_model(SUMMARY, "demo", {}, PLANS["everything"])
    # AAPL moved +5.26% today, MSFT -2.44%: biggest move first, whatever the AI wrote
    assert [p["ticker"] for p in model["sections"]["movers"]] == ["AAPL", "MSFT"]


def test_focus_keeps_the_plan_order():
    model = answer_data_model(SUMMARY, "demo", {}, PLANS["everything"])
    assert [p["ticker"] for p in model["sections"]["focus"]] == ["MSFT", "AAPL"]


def test_answer_title_and_summary_kept():
    """AnswerCard styles the title itself, so it carries no Markdown."""
    model = answer_data_model(SUMMARY, "demo", {}, PLANS["movers"])
    assert model["answer"] == {"title": "Movers", "summary": "Two stood out."}


def test_create_answer_messages():
    message = create_answer_messages(SUMMARY, "demo", {}, PLANS["focus"])[0]
    assert message["version"] == "1.0"
    assert message["createSurface"]["surfaceId"] == ANSWER_SURFACE_ID
    json.dumps(message)
