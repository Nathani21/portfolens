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
        ("Net income was ($416 million).", [("-416", "million")]),
        ("Sales rose 6% ($5 million)", [("6", "%"), ("5", "million")]),  # a remark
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
    assert evidence.amounts == {(Decimal(5), "%", ""), (Decimal(3_000_000), "", "")}


@pytest.mark.parametrize("words, expected", [(3, "Sales were $416 million\u2026"), (4, "Sales were $416 million\u2026"), (9, None)])
def test_clip_keeps_a_number_and_its_unit_together(words, expected):
    text = "Sales were $416 million in all"
    assert clip(text, words) == (expected or text)


INCOME = "Net income was $416 million."
LOSS = "Net loss was $416 million."
BOTH_NEGATIVE = "Net loss was $(416) million and revenue was $(300) million."


@pytest.mark.parametrize(
    "quote, answer, expected",
    [
        (INCOME, LOSS, False),
        (LOSS, INCOME, False),
        (LOSS, LOSS, True),
        (LOSS, "It lost $416 million.", True),
        (LOSS, "It made a $416 million loss.", True),
        ("Net income was ($416 million).", INCOME, False),
        ("Net income was ($416 million).", "Net income was -$416 million.", True),
        (BOTH_NEGATIVE, "Net loss was $416 million and revenue was $300 million.", False),
        (BOTH_NEGATIVE, LOSS, True),
        ("Net loss was $5 million. Revenue was $416 million.", "Revenue was $416 million.", True),
        ("Net loss was $5 million in 2026 and $4 million in 2025.", "The net loss was $4 million in 2025.", True),
        ("Net income (loss) 28,844 33,680", "Net income was 28,844.", True),
        ("Net income (loss) (28,844) 33,680", "Net income was 28,844.", False),
        ("Net income (loss) 28,844 33,680", "Net loss was 28,844.", False),
        ("Net income (loss) (28,844) 33,680", "Net loss was 28,844.", True),
        ("Other income (expense), net 321", "It had a loss of 321.", False),
        ("Income or loss before tax 50", "The loss was 50.", False),
        ("Income before provision for taxes 50", "The loss before taxes was 50.", False),
        ("Income before provision for taxes 50", "Income before taxes was 50.", True),
        ("Provision for income taxes (50)", "It paid 50 in taxes.", True),
        ("Loss (income) before tax 50", "The loss was 50.", True),
        ("Net loss on sales of assets (50)", "Net loss on sales of assets was 50.", True),
        ("Net loss from the sale of assets (50)", "The net loss from the assets was 50.", True),
        ("Provision for credit losses 14,212", "It set aside 14,212 for loans.", True),
        ("Interest expense (1,234)", "Interest expense was 1,234.", True),
        ("Dividends 15,421", "It paid 15,421 in dividends.", True),
        ("Total sales 416 450", "Sales fell to 416 from 450.", True),
        ("(127,446) (120,686)", "It used 127,446, compared with 120,686.", True),
    ],
)
def test_a_loss_never_passes_for_a_profit(quote, answer, expected):
    assert supports(quote, answer) is expected


@pytest.mark.parametrize(
    "answer, expected",
    [
        ("Cash was $5 million.", True),
        ("Cash was 5 million dollars.", True),
        ("Cash was US$5 million.", True),
        ("Cash was 5 million.", True),
        ("There were 5 million shares.", False),
        ("There were 5 million common shares.", False),
        ("It has 5 million customers.", False),
        ("It paid 5 million euros.", False),
        ("It paid \u20ac5 million.", False),
        ("It paid C$5 million.", False),
    ],
)
def test_dollars_are_not_shares_or_euros(answer, expected):
    assert supports("Cash was $5 million.", answer) is expected


def test_in_a_table_a_bracketed_number_is_an_amount():
    assert [f.kind for f in read_figures("Other expense (2026)", in_table=True)] == ["amount"]
    assert [f.kind for f in read_figures("Other expense (fiscal 2026)", in_table=True)] == ["year"]


def test_only_a_plain_number_can_stand_for_a_year():
    assert not supports("Total shareholder return was 2001%.", "In 2001 shareholders earned a return.")
    assert not supports("It paid $2001.", "In 2001 it paid.")
    assert supports("It opened in 2001.", "In 2001 it opened.")


@pytest.mark.parametrize(
    "row",
    [
        "Net income",
        "Net income (loss)",
        "Operating income (loss)",
        "Income before income taxes",
        "Income (loss) before provision for income taxes",
        "Income before interest and tax expense",
        "Net income after dividends on preferred stock",
        "Net income less dividends paid",
        "Income tax benefit",
        "Net revenue after provision for credit losses",
        "Total revenue, net of interest expense",
        "Net cash provided by (used in) operating activities",
    ],
)
def test_no_kind_of_income_can_be_called_a_loss(row):
    assert supports(f"{row} 50 40", "It was 50.")
    assert not supports(f"{row} 50 40", "It made a net loss of 50.")
