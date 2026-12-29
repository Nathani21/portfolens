"""Work out what unit a table row is in. The row says "$ 478,834"; "in millions" is only in the heading.

When the unit isn't clear, scale_of_row() says so with None, and the row's
numbers prove nothing: better no sentence than one that's a million times out.
Pure logic.
"""

import re
from typing import NamedTuple

from report_figures import clip, currency_named, read_figures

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
_NOT_MONEY = re.compile(r"\bratios?\b|\bnumber of\b|\bemployees\b|\bpercent", re.IGNORECASE)
_RATE = re.compile(r"\b(?:margins?|rates?|yields?|returns?)\b", re.IGNORECASE)
_INTRODUCES = re.compile(r"\b(?:following|below|is|are|was|were|shows?|presents?|summari[sz]es)\b", re.IGNORECASE)
_SENTENCE_END = re.compile(r"[.!?][\"'\u201d\u2019)]*(?:\s*\(\d+\))?$")
_YEAR = re.compile(r"\b(?:19|20)\d\d\b")
_BRACKETS = re.compile(r"\([^)]*\)")
_COLUMN_WORDS = frozenset(
    re.findall(
        r"\w+",
        """
        year years fiscal calendar ended ending end as at of or for the and on in to three six nine twelve months month
        quarter quarters first second third fourth q january february march april may june july august september october
        november december jan feb mar apr jun jul aug sep sept oct nov dec change changes percent percentage increase
        decrease variance vs versus note notes reference number total average dollars amounts millions thousands billions
        """,
    )
)
_MONEY_WORD = re.compile(
    r"\b(?:income|sales|revenues?|costs?|expenses?|cash|assets|liabilities|equity|debt|earnings|tax(?:es)?|profits?|loss(?:es)?"
    r"|dividends?|shares?|margin|interest|capital|loans|deposits|securities|provision|fees|compensation|investments?|receivables?"
    r"|inventor(?:y|ies)|payables?|borrowings|goodwill)\b",
    re.IGNORECASE,
)


class TableHeading(NamedTuple):
    """What a table's heading says about the rows below it. Rows make no sense without it."""

    scale: str = ""  # "million" if its figures are in millions, "dollar" if it says plain dollars
    share_scale: str = ""  # the same for numbers of shares, often different
    exceptions: str = ""  # what isn't in that unit, such as "per-share amounts"
    columns: str = ""  # the line with the years, such as "Years ended 2026 2025 2024"
    group: str = ""  # a line above some rows that says they're about shares, such as "Earnings per share:"
    group_has_rows: bool = False
    has_rows: bool = False  # whether rows have started, so the next heading is another table's
    is_unsure: bool = False  # a new block of columns began without saying its unit
    currency: str = ""  # "$" for "(in millions of dollars)"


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
    has_years = is_columns(line, heading)
    if not has_years and is_row(line):
        return heading._replace(has_rows=True, group_has_rows=bool(heading.group))

    about_shares = _SHARES.search(line)
    scale, share_scale = _SCALE.search(line), _SHARE_SCALE.search(_PER_SHARE.sub("", line))
    is_group = about_shares and heading.has_rows and heading.scale and not re.search(r"dollar|except", line, re.IGNORECASE)
    if is_group:  # "Weighted-average shares (in thousands):" is part of the table, not a new one
        own = _ANY_SCALE.search(line)
        if own and not _PER_SHARE.search(line):
            heading = heading._replace(share_scale=own[1].lower())
    elif scale or share_scale or _IN_DOLLARS.search(line):
        main, shares = _read_scales(line, scale, share_scale)
        heading = TableHeading(
            main,
            shares,
            _exceptions(line),
            is_unsure=heading.is_unsure and not main,
            currency=currency_named(line),
            # The years can come just before the unit. If rows came first, they're the last table's
            columns="" if heading.has_rows else heading.columns,
        )
    if has_years:
        if heading.has_rows:
            heading = heading._replace(has_rows=False, is_unsure=heading.is_unsure or bool(heading.scale))
        heading = heading._replace(columns=line)
        if not about_shares and not heading.group_has_rows:
            return heading  # "Earnings per share:" can come just above its own line of years
    return heading._replace(group=line if about_shares and (is_group or not scale) else "", group_has_rows=False)


def _exceptions(line):
    """What a heading line leaves out of its unit, in words."""
    if _PER_SHARE.search(line):
        return "per-share amounts"
    exceptions = line.lower().partition("except")[2]
    return "some rows" if exceptions and not _SHARES.search(exceptions) else ""


def _read_scales(line, scale, share_scale):
    """(scale, share_scale) from a heading line."""
    main = (scale[1] or scale[2]).lower() if scale else "dollar" if _IN_DOLLARS.search(line) else ""
    if share_scale:
        return main, share_scale[1].lower()
    exceptions = _PER_SHARE.sub("", line.lower().partition("except")[2])
    return main, "" if _SHARES.search(exceptions) else main


def is_columns(line, heading):
    """Whether a line is the years above a table's columns, such as "Years ended 2026 2025 2024"."""
    if is_prose(line):
        return False
    label = _BRACKETS.sub(" ", line)
    years = [int(year) for year in _YEAR.findall(label)]
    if "$" in label or len(set(years)) < 2 or max(years) - min(years) > 10:
        return False
    # In order, and a year can have several columns: "2026 2026 2025 2025" or "2026 2025 2026 2025"
    different = list(dict.fromkeys(years))
    repeats = years == different * (len(years) // len(different))
    if different not in (sorted(different), sorted(different, reverse=True)) or not (
        repeats or years in (sorted(years), sorted(years, reverse=True))
    ):
        return False
    if any(figure.kind == "amount" and abs(figure.value) not in years for figure in read_figures(label)):
        return False
    words = [word for word in re.findall(r"[a-z]+", label.lower()) if word not in _COLUMN_WORDS]
    # "Net income 2025 2024" is a row whose amounts look like years. Other words can be a table's
    # title, but only before it has any columns or rows
    return not words or not (heading.columns or heading.has_rows or _MONEY_WORD.search(label))


def is_row(line):
    """Whether a line is a table row: words, then figures up to the end."""
    if is_prose(line):
        return False
    amounts = [figure for figure in read_figures(line, in_table=True) if figure.kind == "amount"]
    return bool(amounts) and not line[amounts[-1].end :].strip(" )%$-\u2013\u2014")


def scale_of_row(line, heading):
    """The unit of a row's figures: "", "thousand", "million"... or None if it isn't clear."""
    figures = read_figures(line, in_table=True)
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
    if heading.group and (heading.exceptions or heading.share_scale != heading.scale):
        return None  # "Net income" below "Earnings per share:" could be either
    if not has_currency and _SHARES.search(label):
        return shares if heading.share_scale == heading.scale else None
    if heading.scale and _NOT_MONEY.search(label):
        return None
    if heading.exceptions == "some rows" and not has_currency and (_RATE.search(label) or not _MONEY_WORD.search(label)):
        return None  # "in millions, except ratios": this could be one of them
    if not heading.scale and has_currency and len(plain) > 1:
        return None  # columns of money, and we never saw the unit
    return main


def measure_of_row(line, heading):
    """What a row's figures count: a currency such as "$", "shares", or "" if it isn't clear."""
    amounts = [figure for figure in read_figures(line, in_table=True) if figure.kind == "amount" and figure.unit != "%"]
    if not amounts:
        return ""
    currency = next((figure.measure for figure in amounts if figure.has_currency), "")
    if currency:
        return currency  # often only a row's first figure has the sign
    label = line[: amounts[0].start]
    if _SHARE_COUNT.search(label) or (_SHARE_LABEL.match(label) and _SHARE_COUNT.search(heading.group)):
        return "shares"
    if _NOT_MONEY.search(label) or _SHARES.search(_PER_SHARE.sub("", label)):
        return ""
    return heading.currency


def describe(heading, start=""):
    """A table heading in words, after `start`, or "" if there's nothing to say."""
    parts = []
    if heading.scale and not heading.is_unsure:
        unit = f"in {heading.scale}s"
        if heading.share_scale != heading.scale:
            unit += f", shares in {heading.share_scale}s" if heading.share_scale else ", except numbers of shares"
        parts.append(unit + (f", except {heading.exceptions}" if heading.exceptions else ""))
    if heading.columns:
        parts.append(f"columns: {clip(heading.columns, 30)}")
    if heading.group:
        parts.append(f"under: {clip(heading.group, 15)}")
    return start + "; ".join(parts) if parts else ""
