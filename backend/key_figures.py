"""A company's main figures for the last few years, from the SEC's structured data.

Companies label every figure in their reports for computers to read (XBRL), and
the SEC publishes the labelled figures. No AI and no reading of tables here.
Pure logic: the caller fetches the data.
"""

import json
from datetime import date
from decimal import Decimal
from typing import NamedTuple

MAX_YEARS = 3  # what an annual report covers
_YEAR_DAYS = range(350, 381)  # a "year" can be 52 or 53 weeks


class YearValue(NamedTuple):
    """One year's value. `period_end` is YYYY-MM-DD text."""

    period_end: str
    value: float


class KeyFigure(NamedTuple):
    """One figure over the years, newest first. `unit` is "USD" or "USD/shares"."""

    name: str
    unit: str
    years: tuple[YearValue, ...]


# What to show, and the labels a company may have used, best first. A label that means
# something slightly different has its own name, so the page never claims more than the data says.
_WANTED = (
    (
        "USD",
        (
            ("Revenues", "Revenue"),
            ("RevenueFromContractWithCustomerExcludingAssessedTax", "Revenue from customers"),
            ("RevenueFromContractWithCustomerIncludingAssessedTax", "Revenue from customers, including sales tax"),
        ),
    ),
    ("USD", (("NetIncomeLoss", "Net income"), ("ProfitLoss", "Net income, including other owners' share"))),
    (
        "USD/shares",
        (("EarningsPerShareDiluted", "Diluted earnings per share"), ("EarningsPerShareBasicAndDiluted", "Earnings per share")),
    ),
)


def key_figures(fetch, accession, period_end):
    """The KeyFigures in one annual report. Any the company didn't label are left out.

    `fetch(label)` returns the SEC's data for a label as JSON text, or None if there isn't any.
    `accession` is the report's number. Older reports are never mixed in: their
    figures can be from before a share split or a correction.
    """
    found = []
    for unit, labels in _WANTED:
        for label, name in labels:
            text = fetch(label)
            years = annual_values(json.loads(text), unit, accession, period_end) if text else ()
            if years:
                found.append(KeyFigure(name, unit, years))
                break
    return tuple(found)


def annual_values(concept, unit, accession, period_end):
    """The full-year values from one report, newest first. Empty unless the report's own year is there."""
    values = {}  # period end -> its values
    for fact in concept["units"].get(unit, []):
        if fact["accn"] == accession and "start" in fact and _is_full_year(fact["start"], fact["end"]):
            values.setdefault(fact["end"], []).append(fact["val"])
    years = [YearValue(end, value) for end in sorted(values, reverse=True) if (value := _one_value(values[end])) is not None]
    return tuple(years[:MAX_YEARS]) if years and years[0].period_end == period_end else ()


def _is_full_year(start, end):
    """Whether two YYYY-MM-DD dates are about a year apart."""
    return (date.fromisoformat(end) - date.fromisoformat(start)).days in _YEAR_DAYS


def _one_value(values):
    """The most exact of a year's values, or None if the others aren't just that one rounded."""
    # The place of the last digit that isn't 0: 6 for 4682000000, 3 for 4681507000, -2 for 4.91
    exact = [(Decimal(str(value)).normalize(), value) for value in values]
    best, answer = min(exact, key=lambda pair: pair[0].as_tuple().exponent)
    for number, _value in exact:
        half_a_digit = Decimal(5).scaleb(number.as_tuple().exponent - 1)
        if number != best and abs(number - best) > half_a_digit:
            return None
    return answer
