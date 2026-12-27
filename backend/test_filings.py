import time

import pytest

from filings import ITEMS, heading_item, html_to_lines, read_report, split_sections


def words(count, word="word"):
    """A paragraph with `count` words."""
    return " ".join([word] * count)


# Built like a real 10-K: hidden data, a contents table, headings in table
# cells, a heading repeated on the next page, and sentences that mention items.
PAGE = f"""<?xml version='1.0'?><!DOCTYPE html>
<html><head><title>aapl-20260926</title><style>p {{ color: red }}</style></head><body>
<div style="display:none"><ix:header><ix:hidden>SECRET 0000320193</ix:hidden></ix:header></div>
<p>UNITED STATES<br/>SECURITIES AND EXCHANGE COMMISSION</p>
<table><tr><td><a href="#b">Item&#160;1.</a></td><td>Business</td><td>1</td></tr>
<tr><td><div>Item 1A.</div></td><td><div>Risk Factors</div></td><td>5</td></tr>
<tr><td>Item 7.</td><td>Management&#8217;s Discussion and Analysis</td><td>20</td></tr>
<tr><td>Item 8.</td><td>Financial Statements</td><td>30</td></tr>
<tr><td>Item 16.</td><td>Form 10-K Summary</td><td>60</td></tr></table>
<p>This report has forward-looking statements. {words(80, "future")}</p>
<!-- <p>Item 2. Properties</p> -->
<p>PART I</p>
<p><span>Item</span> <span>1.&#160;&#160;Business</span></p><p>We make phones &amp; laptops. {words(60)}</p>
<table><tr><td>Item 1A.</td><td>Risk Factors</td></tr></table>
<p>Demand could
fall. {words(60)}</p>
<p>Item 1A. Risk Factors (continued)</p><p>Suppliers could fail. {words(60)}</p>
<p>Item 7.</p><p>Management&#8217;s Discussion and Analysis</p>
<p>Item 8 of this report has the full accounts.</p><p>Sales grew. {words(60)}</p>
<p>Item 8. Financial Statements and Supplementary Data</p>
<table><tr><td>Net sales</td><td><ix:nonFraction name="x">416,161</ix:nonFraction></td></tr></table><p>{words(60)}</p>
</body></html>"""


def test_a_whole_report():
    sections = read_report(PAGE)
    assert [s.item for s in sections] == ["", "1", "1A", "7", "8"]
    opening, business, risks, discussion, statements = sections
    assert opening.title == "Start of the report"
    assert "forward-looking statements" in opening.text
    assert business.title == "Business"
    assert "We make phones & laptops." in business.text
    assert "Demand could fall." in risks.text  # a line break in the source is only a space
    assert "Suppliers could fail." in risks.text  # after the repeated heading
    assert "Sales grew." in discussion.text  # after a sentence that mentions Item 8
    assert "Net sales 416,161" in statements.text
    everything = " ".join(s.text for s in sections)
    for hidden in ("SECRET", "color: red", "aapl-20260926", "Properties"):
        assert hidden not in everything


def test_a_table_row_is_one_line_and_blocks_are_separate_lines():
    page = "<p>One</p><table><tr><td><p>Cash</p></td><td><div>$ 5</div></td></tr><tr><td>Debt</td></tr></table>Two"
    assert html_to_lines(page) == ["One", "Cash $ 5", "Debt", "Two"]


@pytest.mark.parametrize(
    "page, lines",
    [
        ("", []),
        ("<p>  </p>", []),
        ("a < b and c > d", ["a < b and c > d"]),
        ("<b>bo</b>ld &#169; &nbsp;x", ["bold © x"]),
        ("<p>open <script>never closed", ["open"]),
        ("before <!-- never closed", ["before"]),
        ("<tr><td>row never closed</table><p>a</p><p>b</p>", ["row never closed", "a", "b"]),
        ("<style/>kept", ["kept"]),
    ],
)
def test_odd_pages(page, lines):
    assert html_to_lines(page) == lines


@pytest.mark.parametrize(
    "line, item",
    [
        ("Item 1. Business", "1"),
        ("ITEM 1A. RISK FACTORS", "1A"),
        ("Item 1 A. Risk Factors", "1A"),
        ("Item 1C — Cybersecurity 27", "1C"),
        ("PART II, Item 7. Management’s Discussion and Analysis of Financial Condition", "7"),
        ("Item 7. Management's Discussion and Analysis", "7"),
        ("Items 1 and 2. Business and Properties", "1"),
        ("Item 10. Directors, Executive Officers and Corporate Governance", "10"),
        ("Item 16. Form 10-K Summary", "16"),
        ("Item 8.", "8"),
        ("Item 2. Description of Properties", "2"),
        ("Item 7. Bank of America Corporation and Subsidiaries Management’s Discussion and Analysis", "7"),
        ("Item 7 of this report describes our results.", None),
        ("Item 7, together with Management's Discussion and Analysis, describes our results.", None),
        ("Item 1A, Risk Factors", "1A"),
        ("Item 17. Something", None),
        ("Item 2B. Something", None),
        ("Items sold", None),
        ("See Item 7. Management's Discussion", None),
        ("Item 1. Business " + "x" * 200, None),
        ("", None),
    ],
)
def test_heading_item(line, item):
    assert heading_item(line) == item


def test_every_item_recognises_its_own_heading():
    for item, (_title, starts) in ITEMS.items():
        for start in starts:
            assert heading_item(f"Item {item}. {start}") == item


def test_a_report_without_item_headings_is_one_section():
    sections = split_sections(["About us", "We make engines.", "Item 1. Business"])
    assert [(s.item, s.title) for s in sections] == [("", "Full report")]
    assert "engines" in sections[0].text


def test_an_index_at_the_back_doesnt_hide_the_report():
    """GE and Intel list the items with page numbers after the report itself."""
    report = ["About GE Aerospace"] + [f"We make engines. {words(50)}"] * 20
    index = ["Item 1. Business 4-10", "Item 1A. Risk Factors 11", "Item 7. Management's Discussion and Analysis 20"]
    sections = split_sections([*report, *index, "Signatures"])
    assert [s.title for s in sections] == ["Full report"]
    assert "engines" in sections[0].text


@pytest.mark.parametrize("paragraphs", [1, 20])
def test_an_index_at_the_front_doesnt_name_the_whole_report_after_its_last_line(paragraphs):
    index = ["Item 1. Business 1", "Item 1A. Risk Factors 2", "Item 7. Management's Discussion and Analysis 3"]
    sections = split_sections([*index, *[f"We make engines. {words(50)}"] * paragraphs])
    assert [s.title for s in sections] == ["Full report"]


def test_text_before_the_first_known_heading_is_kept():
    lines = ["Item 1. Overview", f"We sell shoes. {words(400)}"]
    for heading in ("1A. Risk Factors", "7. Management's Discussion and Analysis", "8. Financial Statements"):
        lines += [f"Item {heading}", words(200)]
    sections = split_sections(lines)
    assert [s.item for s in sections] == ["", "1A", "7", "8"]
    assert "We sell shoes." in sections[0].text
    assert "\n".join(s.text for s in sections) == "\n".join(lines)  # nothing lost or repeated


@pytest.mark.parametrize(
    "heading, count, title",
    [
        ("Item 16. Form 10-K Summary", 100, "Summary"),
        ("Item 16. Form 10-K Summary", 3_000, "Rest of the report"),
        ("Item 15. Exhibits", 16_000, "Exhibits and Financial Statements"),
        ("Item 15. Exhibits", 50_000, "Rest of the report"),
        ("Item 9. Changes in and Disagreements With Accountants", 50_000, "Changes in Accountants"),
    ],
)
def test_a_very_long_last_section_gets_a_fairer_name(heading, count, title):
    before = words(count // 10)  # JPMorgan has about 13% of its report before the last heading
    lines = ["Item 1. Business", before, "Item 1A. Risk Factors", before, heading, words(count)]
    assert split_sections(lines)[-1].title == title


@pytest.mark.parametrize(
    "count, with_seven, items",
    [
        (3_000, False, ["5", "7", "8"]),  # Bank of America: Item 7's own heading wasn't recognised
        (3_000, True, ["5", "6", "7", "8"]),
        (5, False, ["5", "6", "8"]),
    ],
)
def test_a_long_reserved_section_is_really_item_7(count, with_seven, items):
    lines = ["Item 5. Market for Our Common Stock", words(50), "Item 6. Reserved", words(count)]
    if with_seven:
        lines += ["Item 7. Management's Discussion and Analysis", words(50)]
    lines += ["Item 8. Financial Statements", words(50)]
    assert [s.item for s in split_sections(lines)] == items


def test_no_text_at_all():
    assert split_sections([])[0].text == ""


def test_a_big_page_is_read_quickly():
    """The free server has a tenth of a CPU, so reading must take time in proportion to the size."""
    body = "<p>Item 1. Business</p><p>Item 1A. Risk Factors</p>" * 1000 + "<" * 50_000
    body += "<table><tr><td>" + "<span>1</span>" * 100_000
    started = time.perf_counter()
    read_report(body)
    assert time.perf_counter() - started < 5


def test_a_long_broken_tag_is_read_quickly():
    """Regression: this took time in proportion to the square of its length, so minutes."""
    page = "<" + "a" * 200_000
    started = time.perf_counter()
    assert html_to_lines(page) == [page]
    assert time.perf_counter() - started < 2
