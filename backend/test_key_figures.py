import json

import pytest

from key_figures import annual_values, key_figures

NEW, OLD = "0001045810-26-000021", "0001045810-24-000029"
END = "2026-01-25"
# NVIDIA's real years, and its real earnings per share before and after its 2024 share split
YEARS = [("2025-01-27", END), ("2024-01-29", "2025-01-26"), ("2023-01-30", "2024-01-28")]
QUARTER = ("2025-10-27", END)


def fact(period, value, accession=NEW):
    """One value as the SEC sends it."""
    return {"start": period[0], "end": period[1], "val": value, "accn": accession, "form": "10-K"}


def concept(*facts, unit="USD"):
    """The SEC's data for one label."""
    return {"units": {unit: list(facts)}}


def values(*facts, unit="USD", end=END):
    """annual_values() for some facts, as (period end, value) pairs."""
    return [tuple(year) for year in annual_values(concept(*facts, unit=unit), unit, NEW, end)]


def test_reads_every_year_in_the_report_newest_first():
    facts = [fact(period, value) for period, value in zip(YEARS, (215, 130, 60), strict=True)]
    assert values(*reversed(facts)) == [(END, 215), ("2025-01-26", 130), ("2024-01-28", 60)]


def test_never_mixes_in_an_older_report():
    """The year to January 2024 was 11.93 before the share split, and 1.19 after it."""
    facts = [fact(YEARS[2], 11.93, OLD), fact(YEARS[2], 1.19), fact(YEARS[1], 2.94), fact(YEARS[0], 4.90)]
    ends, amounts = zip(*values(*facts), strict=True)
    assert ends == (END, "2025-01-26", "2024-01-28")
    assert amounts == pytest.approx((4.90, 2.94, 1.19))


def test_ignores_quarters_and_balances():
    balance = {"end": END, "val": 5, "accn": NEW}  # a single day, with no start
    assert values(fact(QUARTER, 60), balance, fact(YEARS[0], 215)) == [(END, 215)]


@pytest.mark.parametrize("facts", [[], [fact(YEARS[1], 130)], [fact(QUARTER, 60)]])
def test_nothing_without_the_reports_own_year(facts):
    assert values(*facts) == []


def test_another_unit_is_ignored():
    assert annual_values(concept(fact(YEARS[0], 5), unit="EUR"), "USD", NEW, END) == ()


@pytest.mark.parametrize(
    "pair, expected",
    [
        ((4_682_000_000, 4_681_507_000), 4_681_507_000),  # one is just rounded
        ((-4_681_507_000, -4_682_000_000), -4_681_507_000),
        ((5, 5), 5),
        ((0, 0), 0),
    ],
)
def test_the_most_exact_of_two_values_wins(pair, expected):
    assert values(*(fact(YEARS[0], value) for value in pair)) == [(END, expected)]
    assert values(*(fact(YEARS[0], value) for value in reversed(pair))) == [(END, expected)]


@pytest.mark.parametrize(
    "pair",
    [
        (215, 300),
        (4.91, 4.92),  # close, but neither is the other one rounded
        (4_682_000_000, 4_681_400_000),  # rounds to 4,681 million
    ],
)
def test_values_that_disagree_are_left_out(pair):
    """In either order, so the answer never depends on which comes first."""
    assert values(*(fact(YEARS[0], value) for value in pair)) == []
    assert values(*(fact(YEARS[0], value) for value in reversed(pair))) == []


def figures(**concepts):
    """key_figures() for a company that used these labels, and the labels it asked for."""
    asked = []

    def fetch(label):
        """The data for one label, or None."""
        asked.append(label)
        return json.dumps(concepts[label]) if label in concepts else None

    return key_figures(fetch, NEW, END), asked


def test_the_three_figures():
    found, asked = figures(
        Revenues=concept(fact(YEARS[0], 215)),
        NetIncomeLoss=concept(fact(YEARS[0], -120)),
        EarningsPerShareDiluted=concept(fact(YEARS[0], 4.90), unit="USD/shares"),
    )
    assert [(f.name, f.unit, f.years[0].value) for f in found] == [
        ("Revenue", "USD", 215),
        ("Net income", "USD", -120),
        ("Diluted earnings per share", "USD/shares", pytest.approx(4.90)),
    ]
    assert len(asked) == 3  # no more requests than needed


def test_another_label_keeps_its_own_name():
    """Apple uses this label, and stopped using Revenues years ago."""
    found, _ = figures(
        Revenues=concept(fact(YEARS[0], 5, OLD)),
        RevenueFromContractWithCustomerExcludingAssessedTax=concept(fact(YEARS[0], 215)),
    )
    assert [(f.name, f.years[0].value) for f in found] == [("Revenue from customers", 215)]


def test_a_company_with_no_labels_we_know():
    assert figures()[0] == ()
