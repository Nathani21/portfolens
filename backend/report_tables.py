"""Work out what unit a table row is in. The row says "$ 478,834"; "in millions" is only in the heading.

When the unit isn't clear, scale_of_row() says so with None, and the row's
numbers prove nothing: better no sentence than one that's a million times out.
Pure logic.
"""

import re
from typing import NamedTuple

from report_figures import clip, read_figures

PROSE_WORDS = 25  # a line this long is a paragraph, whatever it ends with

# "(In millions, except per-share amounts)", "Dollars in millions", "(millions of dollars)"
_SCALE = re.compile(
    r"(?:^|[(,$]\s*|\b(?:dollars|amounts) )in (thousand|million|billion)s\b"
    r"|\((thousand|million|billion)s of (?:u\.s\. )?dollars",
    re.IGNORECASE,
)
_IN_DOLLARS = re.compile(r"\((?:in )?(?:whole |actual |u\.s\. )?dollars\b(?! in)", re.IGNORECASE)
_PER_SHARE = re.compile(r"\bper[- ](?:\w+ )?shares?\b", re.IGNORECASE)
_PER = re.compile(r"\bper[- ][a-z]+", re.IGNORECASE)
_SHARES = re.compile(r"\bshares?\b", re.IGNORECASE)
_SHARE_SCALE = re.compile(r"\bshares?\b[^.;()]{0,60}?\bin (thousand|million|billion)s\b", re.IGNORECASE)
_SHARE_COUNT = re.compile(r"\bshares\b(?=.*\b(?:used|outstanding|issued|diluted|basic)\b)|\b(?:number of|average).*\bshares\b", re.IGNORECASE)
_ANY_SCALE = re.compile(r"\bin (thousand|million|billion)s\b", re.IGNORECASE)
_SHARE_LABEL = re.compile(r"\W*(?:basic|diluted|(?:assuming|effect of) dilution|basic and diluted)\b", re.IGNORECASE)
_NOT_MONEY = re.compile(r"\bratio\b|\bnumber of\b|\bemployees\b|\bpercent", re.IGNORECASE)
_INTRODUCES = re.compile(r"\b(?:following|below|is|are|was|were|shows?|presents?|summari[sz]es)\b", re.IGNORECASE)
_SENTENCE_END = re.compile(r"[.!?][\"'\u201d\u2019)]*(?:\s*\(\d+\))?$")
_YEAR = re.compile(r"\b(?:19|20)\d\d\b")


class TableHeading(NamedTuple):
    """What a table's heading says about the rows below it. Rows make no sense without it."""

    scale: str = ""  # "million" if its figures are in millions, "dollar" if it says plain dollars
    share_scale: str = ""  # the same for numbers of shares, often different
    has_exceptions: bool = False  # "in millions, except per-share amounts"
    columns: str = ""  # the line with the years, such as "Years ended 2026 2025 2024"
    group: str = ""  # a line above some rows that says they're about shares, such as "Earnings per share:"
    has_rows: bool = False  # whether rows have started, so the next heading is another table's
    is_unsure: bool = False  # a new block of columns began without saying its unit


def is_prose(line):
    """Whether a line is a sentence or paragraph, not part of a table."""
    words = len(line.split())
    if words >= PROSE_WORDS:
        return sum(word[:1].isalpha() for word in line.split()) > words * 0.6
    if line.endswith(":"):
        return words >= 6 and bool(_INTRODUCES.search(line))
    return words >= 4 and bool(_SENTENCE_END.search(line))


def next_heading(heading, line):
    """The table heading that holds after `line`, given the one before it."""
    line = line.strip()
    if is_prose(line):
        heading = TableHeading()  # a paragraph ends the table, but may introduce the next one's unit
    is_columns = _is_columns(line)
    if not is_columns and is_row(line):
        return heading._replace(has_rows=True)

    about_shares = _SHARES.search(line)
    scale, share_scale = _SCALE.search(line), _SHARE_SCALE.search(_PER_SHARE.sub("", line))
    is_group = about_shares and heading.has_rows and heading.scale and not re.search(r"dollar|except", line, re.IGNORECASE)
    if is_group:  # "Weighted-average shares (in thousands):" is part of the table, not a new one
        own = _ANY_SCALE.search(line)
        if own and not _PER_SHARE.search(line):
            heading = heading._replace(share_scale=own[1].lower())
    elif scale or share_scale or _IN_DOLLARS.search(line):
        heading = TableHeading(
            *_read_scales(line, scale, share_scale),
            has_exceptions="except" in line.lower() or bool(_PER_SHARE.search(line)),
            # The years can come just before the unit. If rows came first, they're the last table's
            columns="" if heading.has_rows else heading.columns,
        )
    if is_columns:
        if heading.has_rows:
            heading = heading._replace(has_rows=False, is_unsure=bool(heading.scale))
        heading = heading._replace(columns=line)
    return heading._replace(group=line if about_shares and (is_group or not scale) else "")


def _read_scales(line, scale, share_scale):
    """(scale, share_scale) from a heading line."""
    main = (scale[1] or scale[2]).lower() if scale else "dollar" if _IN_DOLLARS.search(line) else ""
    if share_scale:
        return main, share_scale[1].lower()
    exceptions = _PER_SHARE.sub("", line.lower().partition("except")[2])
    return main, "" if _SHARES.search(exceptions) else main


def _is_columns(line):
    """Whether a line is the years above a table's columns: two or more, in order, close together."""
    if "$" in line or is_prose(line):
        return False
    years = [int(year) for year in _YEAR.findall(line)]
    ordered = years in (sorted(set(years)), sorted(set(years), reverse=True))
    if len(years) < 2 or not ordered or max(years) - min(years) > 10:
        return False
    return all(figure.kind != "amount" or int(figure.value) in years for figure in read_figures(line))


def is_row(line):
    """Whether a line is a table row: words, then figures up to the end."""
    if is_prose(line):
        return False
    amounts = [figure for figure in read_figures(line) if figure.kind == "amount"]
    return bool(amounts) and not line[amounts[-1].end :].strip(" )%$-\u2013\u2014")


def scale_of_row(line, heading):
    """The unit of a row's figures: "", "thousand", "million"... or None if it isn't clear."""
    figures = read_figures(line)
    plain = [figure for figure in figures if figure.kind == "amount" and not figure.unit]
    if not plain:
        return ""
    label = line[: plain[0].start]
    has_currency = any(figure.has_currency for figure in plain)
    main = None if heading.is_unsure else "" if heading.scale == "dollar" else heading.scale
    shares = None if heading.is_unsure else "" if heading.share_scale == "dollar" else heading.share_scale

    own = _ANY_SCALE.search(label)
    if own:
        return own[1].lower()
    if not has_currency and _SHARE_COUNT.search(label):
        return shares
    if _PER.search(label):
        return ""
    if _SHARE_LABEL.match(label):  # "Diluted" is earnings per share or a number of shares
        if has_currency:
            return ""
        if _SHARE_COUNT.search(heading.group):
            return shares
        return "" if _PER_SHARE.search(heading.group) else None
    if heading.group and heading.has_exceptions:
        return None  # "Net income" below "Earnings per share:" could be either
    if not has_currency and _SHARES.search(label):
        return shares if heading.share_scale == heading.scale else None
    if heading.scale and _NOT_MONEY.search(label):
        return None
    if not heading.scale and has_currency and len(plain) > 1:
        return None  # columns of money, and we never saw the unit
    return main


def describe(heading, start=""):
    """A table heading in words, after `start`, or "" if there's nothing to say."""
    parts = []
    if heading.scale and not heading.is_unsure:
        unit = f"in {heading.scale}s"
        if heading.share_scale != heading.scale:
            unit += f", shares in {heading.share_scale}s" if heading.share_scale else ", except numbers of shares"
        parts.append(unit + (", except per-share amounts" if heading.has_exceptions else ""))
    if heading.columns:
        parts.append(f"columns: {clip(heading.columns, 30)}")
    if heading.group:
        parts.append(f"under: {clip(heading.group, 15)}")
    return start + "; ".join(parts) if parts else ""
