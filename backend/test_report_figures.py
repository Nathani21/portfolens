from decimal import Decimal

import pytest

from report_figures import clip, evidence_from, read_figures


def amounts(text):
    """(value, unit) for each amount in the text."""
    return [(str(f.value), f.unit) for f in read_figures(text) if f.kind == "amount"]


def supports(quote, answer):
    """Whether every number in the answer is proved by the quote."""
    return all(evidence_from(read_figures(quote)).supports(f) for f in read_figures(answer))


@pytest.mark.parametrize(
    "text, expected",
    [
        ("$1,234.5 Million, 6 percent and Form 10-K", [("1234.5", "million"), ("6", "%")]),
        (".6%", [("0.6", "%")]),
        ("$.75", [("0.75", "")]),
        ("-$416 million", [("-416", "million")]),
        ("$-416 million", [("-416", "million")]),
        ("\u2212416", [("-416", "")]),
        ("$ (416) (1,200 ) ($5)", [("-416", ""), ("-1200", ""), ("-5", "")]),
        ("(6)%", [("-6", "%")]),
        ("rose $5 million (6%)", [("5", "million"), ("6", "%")]),  # brackets around a remark, not a minus
        ("10-12 people, COVID-19", [("10", ""), ("12", ""), ("19", "")]),  # hyphens, not minuses
        ("$12.5B and 3bn", [("12.5", "billion"), ("3", "billion")]),
        ("2021, 2000 stores", [("2000", "")]),
        ("no numbers here", []),
    ],
)
def test_amounts(text, expected):
    assert amounts(text) == expected


@pytest.mark.parametrize(
    "text, years",
    [
        ("In 2026 it grew.", ["2026"]),
        ("at years ended 2025, 2024, and 2023, respectively", ["2025", "2024", "2023"]),
        ("September 26, 2026", ["2026"]),
        ("Apple's 2026 revenue (2025)", ["2026", "2025"]),
        ("fiscal 2026, FY2025", ["2026", "2025"]),
        ("$2026", []),
        ("2026 million", []),
        ("2,026", []),
        ("It has 2026 stores", []),
        ("operates with 2026 stores", []),
        ("Net income 2021 2000 1999", []),
    ],
)
def test_years(text, years):
    assert [f.name for f in read_figures(text) if f.kind == "year"] == years


@pytest.mark.parametrize(
    "quote, answer, expected",
    [
        ("up 6 percent", "up 6.0%", True),
        ("0%", "0.0%", True),
        ("up 6 percent", "up .6%", False),
        ("up 6.4%", "up 6%", False),
        ("0.6%", ".6%", True),
        ("$416,161 million", "$416.2 billion", True),
        ("-$416,161 million", "-$416.2 billion", True),
        ("-$416,161 million", "$416.2 billion", False),
        ("$416,161 million", "-$416.2 billion", False),
        ("(6)%", "Sales fell 6%", True),
        ("(6)%", "Sales rose 6%", False),
        ("on June 26, 2026", "by June 26", True),
        ("on June 26, 2026", "by June 25", False),
        ("on June 26, 2026", "26 people", False),
    ],
)
def test_supports(quote, answer, expected):
    assert supports(quote, answer) is expected


def test_an_unknown_unit_proves_only_what_states_its_own():
    evidence = evidence_from(read_figures("Sales 416 5% 3 million"), None)
    assert evidence.amounts == {(Decimal(5), "%"), (Decimal(3_000_000), "")}


@pytest.mark.parametrize("words, expected", [(3, "Sales were $416 million\u2026"), (4, "Sales were $416 million\u2026"), (9, None)])
def test_clip_keeps_a_number_and_its_unit_together(words, expected):
    text = "Sales were $416 million in all"
    assert clip(text, words) == (expected or text)
