"""Turn a company's annual report (a 10-K web page) into plain text, split into sections.

Pure logic, no network. Works through the page once from start to end, without
building a tree, because these files can be many megabytes and the free server is small.
"""

import html
import re
from typing import NamedTuple

# Every 10-K has the same numbered items. Each has our name for it, then the
# words its heading can start with (lower case, letters and spaces only).
ITEMS = {
    "1": ("Business", ("business",)),
    "1A": ("Risk Factors", ("risk factors",)),
    "1B": ("Unresolved Staff Comments", ("unresolved staff",)),
    "1C": ("Cybersecurity", ("cybersecurity",)),
    "2": ("Properties", ("properties", "description of propert")),
    "3": ("Legal Proceedings", ("legal proceedings",)),
    "4": ("Mine Safety Disclosures", ("mine safety", "submission of matters")),
    "5": ("Market for the Company's Stock", ("market for", "markets for")),
    "6": ("Reserved", ("reserved", "selected")),
    "7": ("Management's Discussion and Analysis", ("managements discussion", "management s discussion")),
    "7A": ("Market Risk", ("quantitative and qualitative",)),
    "8": ("Financial Statements", ("financial statements", "consolidated financial statements")),
    "9": ("Changes in Accountants", ("changes in and disagreements", "changes and disagreements")),
    "9A": ("Controls and Procedures", ("controls and procedures",)),
    "9B": ("Other Information", ("other information",)),
    "9C": ("Foreign Jurisdictions", ("disclosure regarding foreign",)),
    "10": ("Directors and Executives", ("directors",)),
    "11": ("Executive Compensation", ("executive compensation",)),
    "12": ("Stock Ownership", ("security ownership",)),
    "13": ("Related Transactions", ("certain relationships",)),
    "14": ("Accountant Fees", ("principal account",)),
    "15": ("Exhibits and Financial Statements", ("exhibit",)),
    "16": ("Summary", ("form k summary", "summary")),
}
ITEM_ORDER = {item: position for position, item in enumerate(ITEMS)}

MIN_SECTIONS = 3  # fewer than this means we didn't recognise the report's headings
MIN_COVERAGE = 0.5  # the share of the report's text that must come after the first heading
MIN_BEFORE_LAST = 0.05  # the share the sections before the last one must hold together
# Some companies put their accounts, or most of the report, after the last heading.
# Past this many words the last section isn't what its heading says any more.
LONG_LAST_SECTION = {"15": 40_000, "16": 2_000}
LONG_RESERVED = 2_000  # words; Item 6 is only the word "Reserved" since 2021
MAX_HEADING_LENGTH = 200
MAX_HEADINGS = 1000

# "<" inside a tag can't happen, so a stray "<" never makes this scan far ahead.
# "*+" keeps the whole name once matched; plain "*" would retry every shorter name
# when the ">" is missing, which takes ages on a long run of letters.
_TAG = re.compile(r"<(?:(!--)|[!?][^<>]*>|(/?)([A-Za-z][\w:.\-]*+)[^<>]*>)")
_BLOCKS = {
    "address", "article", "blockquote", "br", "center", "dd", "div", "dl", "dt", "h1", "h2", "h3",
    "h4", "h5", "h6", "hr", "li", "ol", "p", "pre", "section", "table", "tbody", "thead", "tr", "ul",
}
# Not part of what a reader sees. ix:header holds the report's hidden figures for computers.
_HIDDEN = {"head", "ix:header", "script", "style"}
_HEADING = re.compile(
    r"(?:part\s+[ivx]+\W+)?items?\s*(1[0-6]|[1-9])\s*\(?([abc])?\)?(?![a-z0-9])(.*)", re.IGNORECASE
)
_NOT_LETTERS = re.compile(r"[^a-z]+")


class Section(NamedTuple):
    """One part of a report. `item` is its number, like "1A", or "" if it isn't a numbered item."""

    item: str
    title: str
    text: str


def html_to_lines(page):
    """The page's visible text as clean, non-empty lines. A table row becomes one line."""
    pieces, position, rows = [], 0, 0
    while match := _TAG.search(page, position):
        pieces.append(page[position : match.start()])
        position = match.end()
        if match[1]:  # a comment
            end = page.find("-->", position)
            position = len(page) if end < 0 else end + 3
            continue
        if not match[3]:  # <!DOCTYPE ...> or <?xml ...?>
            continue
        closing, name = match[2], match[3].lower()
        if name in _HIDDEN and not closing and not match[0].endswith("/>"):
            position = _end_of(page, name, position)
        elif name == "tr":
            rows = max(0, rows + (-1 if closing else 1))
            pieces.append("\n" if rows == (0 if closing else 1) else " ")
        elif name == "table" and closing:
            rows = 0  # in case a row was never closed
            pieces.append("\n")
        elif name in ("td", "th"):
            pieces.append(" ")
        elif name in _BLOCKS:
            pieces.append(" " if rows else "\n")
    pieces.append(page[position:])
    # Line breaks in the source are only spaces to a reader, so they were replaced first.
    text = html.unescape("".join(pieces))
    return [line for raw in text.split("\n") if (line := " ".join(raw.split()))]


def _end_of(page, name, position):
    """The position just after the element's closing tag (or the end of the page)."""
    closing = re.compile(rf"</{re.escape(name)}\s*>", re.IGNORECASE).search(page, position)
    return closing.end() if closing else len(page)


def heading_item(line):
    """The item a line is the heading of, like "7A", or None.

    The words after the number must fit that item, so that a sentence such as
    "Item 7 of this report describes..." doesn't count.
    """
    if len(line) > MAX_HEADING_LENGTH:
        return None
    match = _HEADING.fullmatch(line)
    if not match:
        return None
    item = match[1] + (match[2] or "").upper()
    if item not in ITEMS:
        return None
    words = _NOT_LETTERS.sub(" ", match[3].lower().replace("'", "").replace("\u2019", "")).strip()
    words = words.removeprefix("and ")  # "Items 1 and 2. Business and Properties"
    # Some reports put the title on the next line, leaving only "Item 7." here.
    if not words or words.startswith(ITEMS[item][1]):
        return item
    # "Item 7. Bank of America Corporation Management's Discussion..." is a heading too.
    # The full stop tells it apart from a sentence like "Item 7, Management's Discussion, describes...".
    named = match[3].lstrip().startswith((".", ":")) and any(start in words for start in ITEMS[item][1])
    return item if named else None


def split_sections(lines):
    """The report's sections in order, or one section with everything if they can't be found.

    No text is ever left out: what comes before the first heading (the cover, the
    contents, or an item whose heading we don't know) is a section of its own.

    The same headings also appear in the table of contents, and sometimes on
    every page. So: treat a repeated heading as one, then pick the headings that
    are in the right order and cover the most text. Contents entries cover almost none.

    Some companies only list the items in an index at the front or back, with page
    numbers. Then the headings hold almost no text, or the last one seems to hold
    all of it, and we keep the report in one piece.
    """
    starts = []  # (line number, item)
    for number, line in enumerate(lines):
        item = heading_item(line)
        if item and (not starts or starts[-1][1] != item):
            starts.append((number, item))
            if len(starts) >= MAX_HEADINGS:
                break
    chosen = _best_chain(starts, lines)
    if len(chosen) < MIN_SECTIONS or not _holds_the_report(chosen, lines):
        return [Section("", "Full report", "\n".join(lines))]
    opening = lines[: chosen[0][0]]
    sections = [Section("", "Start of the report", "\n".join(opening))] if opening else []
    for (start, item), (end, _item) in zip(chosen, [*chosen[1:], (len(lines), "")], strict=True):
        text = "\n".join(lines[start:end])
        sections.append(Section(item, ITEMS[item][0], text))
    # Bank of America's Item 7 has a heading we don't recognise, so its text lands in Item 6.
    found = [section.item for section in sections]
    if "6" in found and "7" not in found:
        place = found.index("6")
        if len(sections[place].text.split()) > LONG_RESERVED:
            sections[place] = Section("7", ITEMS["7"][0], sections[place].text)
    last = sections[-1]
    if len(last.text.split()) > LONG_LAST_SECTION.get(last.item, float("inf")):
        sections[-1] = last._replace(title="Rest of the report")
    return sections


def _holds_the_report(chosen, lines):
    """Whether the headings have the report's text under them, or are only an index."""
    first, last = chosen[0][0], chosen[-1][0]
    total = sum(len(line) for line in lines)
    after_first = sum(len(line) for line in lines[first:])
    # Not the headings themselves: in a short report, an index alone could pass
    headings = {number for number, _item in chosen}
    before_last = sum(len(lines[number]) for number in range(first, last) if number not in headings)
    return after_first >= MIN_COVERAGE * total and before_last >= MIN_BEFORE_LAST * total


def _best_chain(starts, lines):
    """The headings, in item order, whose sections hold the most text in total."""
    if not starts:
        return []
    ends = [number for number, _item in starts[1:]] + [len(lines)]
    sizes = [
        sum(len(line) for line in lines[start:end])
        for (start, _item), end in zip(starts, ends, strict=True)
    ]
    best, previous = [], []  # for each heading: the best total ending there, and the one before it
    for i, (_number, item) in enumerate(starts):
        total, before = 0, None
        for j in range(i):
            if ITEM_ORDER[starts[j][1]] < ITEM_ORDER[item] and best[j] > total:
                total, before = best[j], j
        best.append(total + sizes[i])
        previous.append(before)
    chain, i = [], max(range(len(starts)), key=best.__getitem__)
    while i is not None:
        chain.append(starts[i])
        i = previous[i]
    return chain[::-1]


def read_report(page):
    """The sections of a 10-K web page."""
    # Newlines in the source only wrap the code, so turn them into spaces before reading.
    return split_sections(html_to_lines(page.replace("\r", " ").replace("\n", " ")))
