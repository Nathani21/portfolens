import json

import pytest

from layout_agent import (
    CONTENT_ID,
    LAYOUT_SECONDS,
    MAX_COMPONENTS,
    LayoutError,
    build_layout_prompt,
    clean_label,
    clean_sentences,
    layout_answer,
    layout_from_env,
    parse_layout,
)
from portfolio import Holding, Quote, portfolio_summary
from ui_builders import binding_paths, layout_data_model

HOLDINGS = [Holding("AAPL", 10, 150), Holding("MSFT", 6, 250)]
QUOTES = {"AAPL": Quote(price=200, prev_close=190), "MSFT": Quote(price=400, prev_close=410)}
SUMMARY = portfolio_summary(HOLDINGS, QUOTES)
MODEL = layout_data_model(SUMMARY, "demo", {}, "", "")
PATHS = binding_paths(MODEL)


def bind(path):
    return {"@path": path}


def holding_row(ticker, row_id=None):
    """A HoldingRow bound to one holding, the way the prompt's example shows."""
    base = f"/stocks/{ticker}"
    return {
        "id": row_id or f"{ticker.lower()}_row",
        "component": "HoldingRow",
        "ticker": bind(f"{base}/ticker"),
        "shares": bind(f"{base}/shares"),
        "points": bind(f"{base}/sparkline"),
        "sparkTrend": bind(f"{base}/sparkline_trend"),
        "value": bind(f"{base}/value"),
        "change": bind(f"{base}/day"),
        "changeTrend": bind(f"{base}/day_trend"),
        "share": bind(f"{base}/weight_short"),
        "sharePct": bind(f"{base}/weight_pct"),
    }


def reply(components, title="Apple today", summary="Apple rose."):
    return json.dumps({"title": title, "summary": summary, "components": components})


GOOD = [
    {"id": "content", "component": "Column", "children": ["heading", "header", "aapl_row"]},
    {"id": "heading", "component": "SectionTitle", "text": "Apple"},
    {"id": "header", "component": "HoldingsHeader"},
    holding_row("AAPL"),
]


def parse(components, **kwargs):
    return parse_layout(reply(components, **kwargs), PATHS)


# --- happy path ---

def test_good_layout_is_kept():
    title, summary, components = parse(GOOD)
    assert title == "Apple today"
    assert summary == "Apple rose."
    assert [c["id"] for c in components] == ["content", "heading", "header", "aapl_row"]
    assert components[3] == holding_row("AAPL")


def test_stat_cards_in_a_row_with_weight():
    layout = [
        {"id": "content", "component": "Column", "children": ["kpis"]},
        {"id": "kpis", "component": "Row", "children": ["v", "d"]},
        {"id": "v", "component": "StatCard", "label": "Total value",
         "value": bind("/totals/value"), "detail": bind("/totals/count"), "trend": "flat", "weight": 1},
        {"id": "d", "component": "StatCard", "label": "Today",
         "value": bind("/totals/day_amount"), "detail": bind("/totals/day_detail"),
         "trend": bind("/totals/day_trend"), "weight": 1},
    ]
    _, _, components = parse(layout)
    assert components[2]["weight"] == 1
    assert components[3]["trend"] == bind("/totals/day_trend")


def test_card_text_and_divider():
    layout = [
        {"id": "content", "component": "Card", "child": "inner"},
        {"id": "inner", "component": "Column", "children": ["note", "line", "price"]},
        {"id": "note", "component": "Text", "text": "Apple leads", "variant": "caption"},
        {"id": "line", "component": "Divider"},
        {"id": "price", "component": "Text", "text": bind("/stocks/AAPL/value")},
    ]
    _, _, components = parse(layout)
    assert components[4]["text"] == bind("/stocks/AAPL/value")


VALUE = {"id": "v", "component": "Text", "text": bind("/totals/value")}


def test_unknown_properties_are_dropped():
    layout = [{"id": "content", "component": "Column", "children": ["v"], "style": "color:red", "action": "x"}, VALUE]
    _, _, components = parse(layout)
    assert components[0] == {"id": "content", "component": "Column", "children": ["v"]}


def test_row_without_children_gets_an_empty_list():
    layout = [{"id": "content", "component": "Column", "children": ["r", "v"]}, {"id": "r", "component": "Row"}, VALUE]
    _, _, components = parse(layout)
    assert components[1]["children"] == []


# --- numbers only come from our code ---

@pytest.mark.parametrize(
    "text, expected",
    [
        ("Top 3 movers", "Top movers"),
        ("AAPL up 2.5% today", "AAPL up today"),
        ("$1,200 gain", "gain"),
        ("**Bold** [link](x)", "Bold link(x)"),
        ("Q4 results", "results"),
    ],
)
def test_clean_label_removes_words_with_digits_and_markup(text, expected):
    assert clean_label(text) == expected


@pytest.mark.parametrize(
    "text, expected",
    [
        # Seen on the live site as "...starting with NVDA at"
        ("Your largest positions ranked by weight, starting with NVDA at 29.2%.", ""),
        ("NVDA is your biggest holding. It makes up 29.2% of the total. MSFT is next.", "NVDA is your biggest holding. MSFT is next."),
        ("NVDA is **well** ahead", "NVDA is well ahead"),
        ("", ""),
    ],
)
def test_a_summary_never_keeps_half_a_sentence(text, expected):
    assert clean_sentences(text, 200) == expected


def test_a_long_summary_stops_after_a_whole_sentence():
    assert clean_sentences("NVDA is ahead. MSFT is next in line.", 20) == "NVDA is ahead."


def test_digits_removed_from_title_summary_and_labels():
    layout = [
        {"id": "content", "component": "Column", "children": ["t", "v"]},
        {"id": "t", "component": "SectionTitle", "text": "Top 3 movers"},
        VALUE,
    ]
    title, summary, components = parse(layout, title="Up 5% today", summary="Apple led today. It rose 2%.")
    assert title == "Up today"
    assert summary == "Apple led today."
    assert components[1]["text"] == "Top movers"


def test_title_of_only_numbers_is_rejected():
    with pytest.raises(LayoutError, match="no title"):
        parse(GOOD, title="2026")


@pytest.mark.parametrize(
    "value",
    [
        "$200.00",  # a literal where a binding is needed
        bind("/stocks/TSLA/value"),  # not a holding
        bind("/stocks/AAPL/price"),  # not a field
        bind("/totals"),  # not a value
        bind("/answer/title"),  # ours, not the AI's
        {"@path": "/totals/value", "extra": 1},
        {"path": "/totals/value"},
    ],
)
def test_bad_bindings_are_rejected(value):
    row = {**holding_row("AAPL"), "value": value}
    with pytest.raises(LayoutError):
        parse([GOOD[0], GOOD[1], GOOD[2], row])


def test_one_component_cant_mix_two_holdings():
    """Regression guard: MSFT's value beside AAPL's ticker would mislead."""
    row = {**holding_row("AAPL"), "value": bind("/stocks/MSFT/value")}
    with pytest.raises(LayoutError, match="mixes data from AAPL, MSFT"):
        parse([GOOD[0], GOOD[1], GOOD[2], row])


def test_stat_card_trend_literal_must_be_known():
    layout = [
        {"id": "content", "component": "Row", "children": ["s"]},
        {"id": "s", "component": "StatCard", "label": "x", "value": bind("/totals/value"),
         "detail": bind("/totals/count"), "trend": "sideways"},
    ]
    with pytest.raises(LayoutError):
        parse(layout)


# --- only allowed components and values ---

@pytest.mark.parametrize("component_type", ["Button", "TextField", "List", "Badge", "AnswerCard", "Image"])
def test_component_types_outside_the_ai_list_are_rejected(component_type):
    with pytest.raises(LayoutError, match="isn't allowed"):
        parse([{"id": "content", "component": component_type}])


@pytest.mark.parametrize(
    "component",
    [
        {"id": "content", "component": "Text", "text": "x", "variant": "h1"},
        {"id": "content", "component": "Row", "children": [], "justify": "left"},
        {"id": "content", "component": "Column", "children": [], "weight": 0},
        {"id": "content", "component": "Column", "children": [], "weight": 9},
        {"id": "content", "component": "Column", "children": [], "weight": True},
        {"id": "content", "component": "Column", "children": [], "weight": "1"},
        {"id": "content", "component": "Column", "children": "header"},
        {"id": "content", "component": "Column", "children": {"path": "/positions", "componentId": "r"}},
        {"id": "content", "component": "Card"},
        {"id": "content", "component": "SectionTitle", "text": bind("/totals/value")},
    ],
)
def test_bad_property_values_are_rejected(component):
    with pytest.raises(LayoutError):
        parse([component])


@pytest.mark.parametrize("bad_id", ["root", "answer_card", "mode_badge", "missing", "1row", "a-b", "", None])
def test_reserved_and_invalid_ids_are_rejected(bad_id):
    layout = [
        {"id": "content", "component": "Column", "children": [bad_id] if isinstance(bad_id, str) else []},
        {"id": bad_id, "component": "Divider"},
    ]
    with pytest.raises(LayoutError):
        parse(layout)


# --- one tree under "content" ---

@pytest.mark.parametrize(
    "layout, message",
    [
        ([{"id": "main", "component": "Column"}], "content"),
        ([{"id": "content", "component": "Column", "children": ["ghost"]}], "doesn't exist"),
        (
            [
                {"id": "content", "component": "Column", "children": ["a", "a"]},
                {"id": "a", "component": "Divider"},
            ],
            "more than once",
        ),
        (
            [
                {"id": "content", "component": "Column", "children": ["a", "b"]},
                {"id": "a", "component": "Column", "children": ["c"]},
                {"id": "b", "component": "Column", "children": ["c"]},
                {"id": "c", "component": "Divider"},
            ],
            "more than once",
        ),
        (
            [
                {"id": "content", "component": "Column", "children": ["a"]},
                {"id": "a", "component": "Column", "children": ["content"]},
            ],
            "more than once",
        ),
        (
            [
                {"id": "content", "component": "Column", "children": []},
                {"id": "a", "component": "Column", "children": ["b"]},
                {"id": "b", "component": "Column", "children": ["a"]},
            ],
            "not inside content",
        ),
        (
            [
                {"id": "content", "component": "Card", "child": "inner"},
                {"id": "inner", "component": "Divider"},
                {"id": "lonely", "component": "Divider"},
            ],
            "not inside content",
        ),
        (
            [
                {"id": "content", "component": "Column", "children": []},
                {"id": "content", "component": "Divider"},
            ],
            "Duplicate",
        ),
    ],
)
def test_tree_rules(layout, message):
    with pytest.raises(LayoutError, match=message):
        parse(layout)


def test_too_many_components():
    layout = [{"id": "content", "component": "Column", "children": [f"d{i}" for i in range(MAX_COMPONENTS)]}]
    layout += [{"id": f"d{i}", "component": "Divider"} for i in range(MAX_COMPONENTS)]
    with pytest.raises(LayoutError, match="more than"):
        parse(layout)


@pytest.mark.parametrize("text", ["not json", "[]", json.dumps({"title": "x", "summary": "", "components": []}), None])
def test_unusable_replies(text):
    with pytest.raises(LayoutError):
        parse_layout(text, PATHS)


# --- prompt, schema and setting ---

def test_prompt_lists_paths_holdings_and_question():
    prompt = build_layout_prompt("How is Apple?", SUMMARY["positions"], PATHS)
    assert "/totals/value" in prompt
    assert "/stocks/TICKER/sparkline" in prompt
    assert "- AAPL:" in prompt and "- MSFT:" in prompt
    assert prompt.rstrip().endswith("Question: How is Apple?")
    assert f'"id": "{CONTENT_ID}"' in prompt


@pytest.mark.parametrize("value, expected", [("a2ui", "a2ui"), (" A2UI ", "a2ui"), ("plan", "plan"), ("", "plan"), (None, "plan"), ("magic", "plan")])
def test_layout_from_env(value, expected):
    assert layout_from_env(value) == expected


# --- layout_answer ---

class FakeClient:
    def __init__(self, reply=None, error=None):
        self.reply, self.error, self.calls = reply, error, []

    def generate(self, prompt, schema=None, max_seconds=None):
        self.calls.append((prompt, schema, max_seconds))
        if self.error:
            raise self.error
        return self.reply


def test_layout_answer_sends_no_schema():
    """Regression: a schema listing only id and component made strict models leave out all data."""
    client = FakeClient(reply(GOOD))
    layout, reason = layout_answer("How is Apple?", SUMMARY["positions"], PATHS, client)
    assert reason is None
    assert layout[0] == "Apple today"
    assert client.calls[0][1:] == (None, LAYOUT_SECONDS)


def test_layout_answer_logs_and_falls_back_on_ai_error(caplog):
    client = FakeClient(error=RuntimeError("HTTP 429: Rate limit exceeded"))
    with caplog.at_level("WARNING", logger="layout_agent"):
        layout, reason = layout_answer("q", SUMMARY["positions"], PATHS, client)
    assert layout is None
    assert "couldn't answer" in reason
    assert "AI call failed" in caplog.text and "429" in caplog.text


def test_layout_answer_logs_why_a_layout_was_rejected(caplog):
    client = FakeClient(reply([{"id": "content", "component": "Button"}]))
    with caplog.at_level("WARNING", logger="layout_agent"):
        layout, reason = layout_answer("q", SUMMARY["positions"], PATHS, client)
    assert layout is None
    assert "layout couldn't be used" in reason
    assert "Button" in caplog.text


# --- repairs for common slips ---

def test_loose_pieces_are_added_to_content_in_order():
    """Regression: a free model listed sections but never put them under content.

    Real log: "Components not inside content: aapl_row, ..., top_mover_card, top_row".
    """
    layout = [
        {"id": "content", "component": "Column", "children": ["top_row"]},
        {"id": "top_row", "component": "Row", "children": ["top_mover_card"]},
        {"id": "top_mover_card", "component": "StatCard", "label": "Top mover",
         "value": bind("/stocks/AAPL/value"), "detail": bind("/stocks/AAPL/day"), "weight": 1},
        {"id": "movers_title", "component": "SectionTitle", "text": "Movers"},
        {"id": "holdings_header", "component": "HoldingsHeader"},
        holding_row("AAPL"),
        holding_row("MSFT"),
    ]
    _, _, components = parse(layout)
    assert components[0]["children"] == ["top_row", "movers_title", "holdings_header", "aapl_row", "msft_row"]


def test_content_with_no_children_collects_everything():
    layout = [{"id": "content", "component": "Column"}, VALUE]
    _, _, components = parse(layout)
    assert components[0]["children"] == ["v"]


def test_loose_loop_is_still_rejected():
    layout = [
        {"id": "content", "component": "Column", "children": []},
        {"id": "a", "component": "Column", "children": ["b"]},
        {"id": "b", "component": "Column", "children": ["a"]},
    ]
    with pytest.raises(LayoutError, match="not inside content"):
        parse(layout)


def test_root_is_renamed_to_content():
    layout = [{"id": "root", "component": "Column", "children": ["v"]}, VALUE]
    _, _, components = parse(layout)
    assert components[0]["id"] == "content"
    assert components[0]["children"] == ["v"]


def test_root_is_still_reserved_when_content_exists():
    layout = [
        {"id": "content", "component": "Column", "children": ["root"]},
        {"id": "root", "component": "Divider"},
    ]
    with pytest.raises(LayoutError, match="reserved"):
        parse(layout)


# --- the answer must show something ---

def test_empty_content_is_rejected():
    """Regression: a free model replied with only an empty "content" Column, drawing nothing."""
    with pytest.raises(LayoutError, match="no portfolio data"):
        parse([{"id": "content", "component": "Column", "children": []}])


def test_words_only_layout_is_rejected():
    layout = [
        {"id": "content", "component": "Column", "children": ["t", "note"]},
        {"id": "t", "component": "SectionTitle", "text": "Your holdings"},
        {"id": "note", "component": "Text", "text": "They are doing fine."},
    ]
    with pytest.raises(LayoutError, match="no portfolio data"):
        parse(layout)


def test_one_bound_text_is_enough():
    layout = [
        {"id": "content", "component": "Column", "children": ["v"]},
        {"id": "v", "component": "Text", "text": bind("/totals/value")},
    ]
    assert parse(layout)[2][1]["text"] == bind("/totals/value")


def test_prompt_asks_for_data():
    assert "always show some data" in build_layout_prompt("q", SUMMARY["positions"], PATHS)


# --- CodeRabbit review fixes ---

@pytest.mark.parametrize("component_type", [[], {}, ["Column"], {"type": "Column"}, 7, None])
def test_non_string_component_type_is_rejected_not_crashed(component_type):
    """Regression: an unhashable type ([] or {}) raised TypeError and could reach /ask as a 500."""
    with pytest.raises(LayoutError, match="isn't allowed"):
        parse([{"id": "content", "component": component_type}])


@pytest.mark.parametrize(
    "component, missing",
    [
        ({"id": "s", "component": "StatCard", "label": "x", "trend": bind("/totals/day_trend")}, "value"),
        ({"id": "s", "component": "StatCard", "value": bind("/totals/value")}, "label"),
        ({"id": "s", "component": "HoldingRow", "ticker": bind("/stocks/AAPL/ticker")}, "value, change"),
        ({"id": "s", "component": "Text", "variant": "caption"}, "text"),
        ({"id": "s", "component": "SectionTitle"}, "text"),
    ],
)
def test_components_that_would_draw_blank_are_rejected(component, missing):
    """Regression: a StatCard with only a trend passed and drew an empty tile."""
    layout = [{"id": "content", "component": "Column", "children": ["s", "v"]}, component, VALUE]
    with pytest.raises(LayoutError, match=f"needs {missing}"):
        parse(layout)


def test_unexpected_crash_in_checks_falls_back(monkeypatch, caplog):
    """Defence in depth: any bug in parse_layout gives the dashboard, never a 500."""
    import layout_agent

    def boom(text, allowed_paths):
        raise KeyError("bug")

    monkeypatch.setattr(layout_agent, "parse_layout", boom)
    with caplog.at_level("ERROR", logger="layout_agent"):
        layout, reason = layout_answer("q", SUMMARY["positions"], PATHS, FakeClient(reply(GOOD)))
    assert layout is None
    assert "layout couldn't be used" in reason
    assert "AI layout check crashed" in caplog.text