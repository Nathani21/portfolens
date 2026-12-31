import json

import pytest

from agent import (
    FALLBACK_PLAN,
    MAX_SECTIONS,
    PlanError,
    build_prompt,
    clean_question,
    clean_summary,
    clean_text,
    holding_line,
    parse_plan,
    plan_answer,
)
from portfolio import DEMO_HOLDINGS, portfolio_summary
from prices import FakePrices

QUOTES = {h.ticker: FakePrices().quote(h.ticker) for h in DEMO_HOLDINGS}
POSITIONS = portfolio_summary(list(DEMO_HOLDINGS), QUOTES)["positions"]
KNOWN = {p["ticker"] for p in POSITIONS}


def plan_json(**overrides):
    """A valid AI reply as JSON text, with some fields replaced."""
    reply = {
        "title": "Today's movers",
        "summary": "A few holdings moved more than the rest.",
        "sections": [{"kind": "kpis"}, {"kind": "movers", "limit": 2}],
    }
    reply.update(overrides)
    return json.dumps(reply)


class FakeClient:
    """Returns a fixed reply and remembers the prompt it was given."""

    def __init__(self, reply=None, error=None):
        """`reply` is returned by generate(); `error` is raised instead if given."""
        self.reply = reply
        self.error = error
        self.prompts = []

    def generate(self, prompt, schema=None, max_seconds=None):
        """Record the prompt, then return the reply or raise the error."""
        self.prompts.append(prompt)
        if self.error:
            raise self.error
        return self.reply


# --- clean_question / clean_text ---

def test_clean_question_collapses_spaces():
    assert clean_question("  what   moved\ntoday? ") == "what moved today?"


@pytest.mark.parametrize("text, message", [("   ", "Ask a question"), ("x" * 301, "under 300")])
def test_clean_question_rejects(text, message):
    with pytest.raises(ValueError, match=message):
        clean_question(text)


def test_clean_text_strips_markup_and_cuts():
    assert clean_text("**Big** [link](x) <b>moves</b>", 100) == "Big link(x) bmoves/b"
    assert clean_text("a" * 80, 60) == "a" * 60


# --- parse_plan ---

def test_parse_plan_valid():
    plan = parse_plan(plan_json(), KNOWN)
    assert plan == {
        "title": "Today's movers",
        "summary": "A few holdings moved more than the rest.",
        "sections": [{"kind": "kpis"}, {"kind": "movers", "limit": 2}],
    }


def test_parse_plan_drops_summary_with_numbers():
    """Regression guard: the AI must never put figures on screen."""
    plan = parse_plan(plan_json(summary="NVDA rose 2.6% today."), KNOWN)
    assert plan["summary"] == ""


def test_parse_plan_replaces_title_with_numbers():
    """Regression guard: the title is AI text too, so the same no-numbers rule applies."""
    plan = parse_plan(plan_json(title="Portfolio gained 99%"), KNOWN)
    assert plan["title"] == "Your portfolio"
    assert plan["sections"]  # the rest of the plan is still used


def test_parse_plan_keeps_titles_without_numbers():
    assert parse_plan(plan_json(title="Biggest movers today"), KNOWN)["title"] == "Biggest movers today"


def test_parse_plan_focus_keeps_only_held_tickers():
    reply = plan_json(sections=[{"kind": "focus", "tickers": ["nvda", "TSLA", "NVDA", "AAPL", 5]}])
    assert parse_plan(reply, KNOWN)["sections"] == [{"kind": "focus", "tickers": ["NVDA", "AAPL"]}]


def test_parse_plan_skips_focus_without_known_tickers():
    reply = plan_json(sections=[{"kind": "focus", "tickers": ["TSLA"]}, {"kind": "holdings"}])
    assert parse_plan(reply, KNOWN)["sections"] == [{"kind": "holdings"}]


def test_parse_plan_skips_unknown_and_repeated_kinds():
    reply = plan_json(sections=[{"kind": "chart"}, {"kind": "kpis"}, {"kind": "kpis"}, "junk"])
    assert parse_plan(reply, KNOWN)["sections"] == [{"kind": "kpis"}]


@pytest.mark.parametrize("limit, expected", [(0, 1), (50, 10), ("3", 3), (True, 3), (None, 3)])
def test_parse_plan_movers_limit(limit, expected):
    reply = plan_json(sections=[{"kind": "movers", "limit": limit}])
    section = parse_plan(reply, KNOWN)["sections"][0]
    # "3" (a string) isn't a whole number, so it gets the default, which is also 3
    assert section == {"kind": "movers", "limit": expected}


def test_parse_plan_caps_sections():
    sections = [{"kind": k} for k in ("kpis", "holdings", "movers")] + [
        {"kind": "focus", "tickers": ["AAPL"]}
    ]
    plan = parse_plan(plan_json(sections=sections), KNOWN)
    assert len(plan["sections"]) == MAX_SECTIONS


def test_parse_plan_cleans_title():
    plan = parse_plan(plan_json(title="**Tech** <script>exposure</script>"), KNOWN)
    assert plan["title"] == "Tech scriptexposure/script"


@pytest.mark.parametrize(
    "text, message",
    [
        ("not json", "valid JSON"),
        (None, "valid JSON"),
        # Python refuses to read a number this long
        pytest.param('{"title": "t", "extra": ' + "9" * 5000 + "}", "valid JSON", id="huge-number"),
        pytest.param("[" * 100_000, "valid JSON", id="too-deep"),
        ("[1, 2]", "wasn't a plan"),
        (plan_json(title="   "), "no title"),
        (plan_json(title=42), "no title"),
        (plan_json(sections=[]), "any sections"),
        (plan_json(sections="kpis"), "any sections"),
        (plan_json(sections=[{"kind": "chart"}]), "any sections"),
    ],
)
def test_parse_plan_rejects(text, message):
    with pytest.raises(PlanError, match=message):
        parse_plan(text, KNOWN)


# --- build_prompt ---

def test_prompt_lists_holdings_and_question():
    prompt = build_prompt("What moved today?", POSITIONS)
    for ticker in KNOWN:
        assert f"- {ticker}:" in prompt
    assert prompt.endswith("Question: What moved today?")
    assert "never write numbers" in prompt


# --- plan_answer ---

def test_plan_answer_uses_ai_plan():
    client = FakeClient(reply=plan_json())
    plan, reason = plan_answer("What moved?", POSITIONS, client)
    assert reason is None
    assert plan["sections"][1] == {"kind": "movers", "limit": 2}
    assert "Question: What moved?" in client.prompts[0]


def test_plan_answer_without_client_falls_back():
    plan, reason = plan_answer("What moved?", POSITIONS, None)
    assert plan == FALLBACK_PLAN
    assert "switched on" in reason


def test_plan_answer_falls_back_when_ai_fails():
    plan, reason = plan_answer("What moved?", POSITIONS, FakeClient(error=TimeoutError()))
    assert plan == FALLBACK_PLAN
    assert "couldn't answer" in reason


def test_plan_answer_logs_why_the_ai_failed(caplog):
    """Regression: the fallback used to hide the error, so a 401 looked like a timeout."""
    error = RuntimeError("401 UNAUTHENTICATED")
    with caplog.at_level("WARNING", logger="agent"):
        plan, _ = plan_answer("What moved?", POSITIONS, FakeClient(error=error))
    assert plan == FALLBACK_PLAN
    warnings = [r for r in caplog.records if r.name == "agent" and r.levelname == "WARNING"]
    assert len(warnings) == 1
    assert "RuntimeError" in warnings[0].getMessage()
    assert "401 UNAUTHENTICATED" in warnings[0].getMessage()
    assert warnings[0].getMessage().startswith("AI call failed")  # not "Gemini": any provider


def test_plan_answer_falls_back_on_bad_reply():
    plan, reason = plan_answer("What moved?", POSITIONS, FakeClient(reply="nope"))
    assert plan == FALLBACK_PLAN
    assert "valid JSON" in reason


def test_fallback_plan_is_a_copy():
    plan, _ = plan_answer("q", POSITIONS, None)
    plan["sections"].clear()
    assert FALLBACK_PLAN["sections"]


# --- unknown percentages (CodeRabbit on #28) ---

def test_holding_line_with_known_numbers():
    line = holding_line({"ticker": "AAPL", "weight_pct": 19.04, "day_change_pct": 1.137})
    assert line == "- AAPL: 19.0% of the portfolio, today +1.14%"

def test_zero_percentages_stay_zero():
    """A real 0.0 is a number, not "unknown" (a truthiness check would mix them up)."""
    line = holding_line({"ticker": "AAPL", "weight_pct": 0.0, "day_change_pct": 0.0})
    assert line == "- AAPL: 0.0% of the portfolio, today +0.00%"

def test_unknown_percentages_are_not_zero():
    """Regression: None was shown to the AI as +0.00% (a false "didn't move")."""
    line = holding_line({"ticker": "AAPL", "weight_pct": None, "day_change_pct": None})
    assert line == "- AAPL: share of the portfolio unknown, today's change unknown"
    assert "0.0" not in line


def test_both_prompts_use_unknown():
    from layout_agent import build_layout_prompt

    positions = [{"ticker": "AAPL", "weight_pct": 50.0, "day_change_pct": None}]
    for prompt in (build_prompt("q", positions), build_layout_prompt("q", positions, {"/totals/value"})):
        assert "- AAPL: 50.0% of the portfolio, today's change unknown" in prompt
        assert "+0.00%" not in prompt


def test_plan_answer_survives_a_crash_in_our_checks(monkeypatch, caplog):
    def crash(text, known_tickers):
        """Fail in a way parse_plan never should."""
        raise RuntimeError("a bug")

    monkeypatch.setattr("agent.parse_plan", crash)
    plan, reason = plan_answer("What moved?", POSITIONS, FakeClient(reply=plan_json()))
    assert plan == FALLBACK_PLAN
    assert "couldn't be used" in reason
    assert "a bug" in caplog.text


# --- the AI's one-sentence summary ---

@pytest.mark.parametrize(
    "text, expected",
    [
        ("NVDA is **well** ahead of the rest.", "NVDA is well ahead of the rest."),
        # Seen on the live site as "...starting with NVDA at"
        ("Your largest positions ranked by weight, starting with NVDA at 29.2%.", ""),
        ("U.S. stocks rose 2%.", ""),
        ("U.S. stocks rose today.", "U.S. stocks rose today."),
        ("", ""),
    ],
)
def test_a_summary_is_whole_or_missing(text, expected):
    assert clean_summary(text) == expected


def test_a_long_summary_ends_after_a_whole_word():
    summary = clean_summary("ahead, " * 100)
    assert summary.endswith("ahead\u2026")
    assert len(summary) <= 201
