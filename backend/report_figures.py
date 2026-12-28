"""Read the numbers in a text by what they mean: amounts (with a sign and a unit), years and days.

"$2,026" is an amount, "in 2026" is a year and "June 26" is a day, so one
can't be used as proof of another. Pure logic.
"""

import re
from decimal import Decimal
from typing import NamedTuple

UNITS = {"": 1, "thousand": 10**3, "million": 10**6, "billion": 10**9, "trillion": 10**12}
_LETTER_UNITS = {"k": "thousand", "m": "million", "mn": "million", "b": "billion", "bn": "billion", "t": "trillion"}
ROUNDING = Decimal("0.005")  # a rounded figure may be at most 0.5% off

_NUMBER = r"(?:\d{1,3}(?:,\d{3})+(?!\d)|\d+)(?:\.\d+)?|(?<![\w.])\.\d+"
_FIGURE = re.compile(
    r"(?P<minus>(?<![\w)\]])[-\u2010-\u2013\u2212])?"
    r"(?:(?P<currency>(?:US)?[$\u20ac\u00a3]\s*)(?P<minus2>[-\u2010-\u2013\u2212])?)?"
    r"(?P<open>\(\s*(?P<inner>[$\u20ac\u00a3]\s*)?)?"
    rf"(?P<number>{_NUMBER})"
    r"(?P<close>\s*\))?"
    r"(?:\s*(?P<unit>thousand|million|billion|trillion|percent|%)|(?P<letter>bn|mn|[kmbt])\b)?",
    re.IGNORECASE,
)
_FORM_NAME = re.compile(r"\b(?:form\s+)?10-[KQ]\b", re.IGNORECASE)
_MONTH = (
    r"(?:January|February|March|April|May|June|July|August|September|October|November|December"
    r"|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept?|Oct|Nov|Dec)\.?"
)
_AFTER_MONTH = re.compile(rf"\b({_MONTH})\s*$")
_YEAR = re.compile(r"(?:19|20)\d\d")
# What comes just before a year, as opposed to an amount that looks like one
_BEFORE_YEAR = re.compile(
    rf"(?:^|[.!?;(\u2022]|\bfy|['\u2019]s|\bq[1-4]"
    r"|\b(?:in|of|for|from|to|since|by|during|until|through|than|versus|vs|with|and|or|between|before|after"
    r"|the|its|their|our|both|early|late|mid|end|ended|ending|due|as|at|fiscal|calendar|years?|quarter|half)[.-]?"
    rf"|\b{_MONTH}(?:\s+\d{{1,2}})?,?"
    r"|\b(?:19|20)\d\d(?:\s*,|,?\s+(?:and|or|to|through))"
    r")\s*$",
    re.IGNORECASE,
)
_COUNTED = re.compile(
    r"\s*(?:dollars|employees|people|workers|stores|shares|countries|customers|locations|products|patents|units)\b",
    re.IGNORECASE,
)
# "a loss of $416 million" says the same as "-$416 million"
_NEGATIVE_BEFORE = re.compile(
    r"\b(?:loss(?:es)?|lost|negative|deficit|used|outflows?|paid|spent|decreas\w*|declin\w*|fell|fall\w*|down"
    r"|drop\w*|reduc\w*|lower\w*|shr[aiu]nk)\b",
    re.IGNORECASE,
)
_NEGATIVE_AFTER = re.compile(
    r"\s*(?:dollars?\s+)?(?:(?:net|operating)\s+)?(?:loss|deficit|decrease|decline|drop|outflow|lower)\b", re.IGNORECASE
)


class Figure(NamedTuple):
    """One number in a text."""

    kind: str  # "amount", "year" or "day"
    value: Decimal  # with its sign, before the unit
    unit: str  # "", "%", "thousand", "million"...
    places: int  # digits after the decimal point
    name: str  # what a year or day is compared by, such as "2026" or "sep 26"
    has_currency: bool
    start: int
    end: int
    may_be_negative: bool = False  # written without a sign, but the words say it's a loss or a fall

    @property
    def exact(self):
        """The value in full: 416.2 million is 416200000."""
        return self.value * UNITS.get(self.unit, 1)


def read_figures(text):
    """Every number in the text, in order. The name "10-K" doesn't count."""
    if not any(letter.isdigit() for letter in text):
        return []  # most lines of a report
    text = _FORM_NAME.sub(lambda name: " " * len(name[0]), text)
    negative = _NEGATIVE_BEFORE.search(text)
    negative_from = negative.end() if negative else len(text)
    return [_figure(match, text, negative_from) for match in _FIGURE.finditer(text)]


def _figure(match, text, negative_from):
    """The Figure for one regex match. `negative_from` is where the first word such as "loss" ends."""
    number = match["number"]
    after = text[match.end() : match.end() + 60]
    unit = (match["unit"] or "").lower().replace("percent", "%") or _LETTER_UNITS.get((match["letter"] or "").lower(), "")
    has_currency = bool(match["currency"] or match["inner"])
    in_brackets = bool(match["open"] and match["close"])
    value = Decimal(number.replace(",", ""))
    kind, name = "amount", ""
    if number.isdigit() and not (unit or has_currency or match["minus"] or match["minus2"]):
        # Read from the number itself, so that "(2026)" counts as after a bracket
        lead = text[max(match.start("number") - 40, 0) : match.start("number")]
        month = _AFTER_MONTH.search(lead)
        if month and len(number) <= 2:
            kind, name = "day", f"{month[1][:3].lower()} {int(number)}"
        elif _YEAR.fullmatch(number) and _BEFORE_YEAR.search(lead) and not _COUNTED.match(after):
            kind, name = "year", number
    if kind == "amount" and (match["minus"] or match["minus2"] or in_brackets):
        value = -value  # accountants write a negative number in brackets
    return Figure(
        kind, value, unit, len(number.partition(".")[2]), name, has_currency, match.start(), match.end(),
        value > 0 and bool(negative_from <= match.start() or _NEGATIVE_AFTER.match(after)),
    )  # fmt: skip


class Evidence(NamedTuple):
    """The numbers that quotes prove: what an answer may use."""

    amounts: frozenset = frozenset()  # (value in full, "%" or "")
    years: frozenset = frozenset()
    days: frozenset = frozenset()

    def __or__(self, other):
        """Both together."""
        return Evidence(*(mine | theirs for mine, theirs in zip(self, other, strict=True)))

    def supports(self, figure):
        """Whether a figure in an answer is one of these, or a close rounding of one."""
        if figure.kind == "day":
            return figure.name in self.days
        if figure.kind == "year":
            return figure.name in self.years or (figure.value, "") in self.amounts
        percent = "%" if figure.unit == "%" else ""
        for exact, unit in self.amounts:
            if unit != percent:
                continue
            slack = 0
            if figure.unit in UNITS and figure.unit:  # "416" alone is never a rounding
                # Half of the last digit shown: 0.05 billion for "416.2 billion"
                half_digit = Decimal("0.5") * UNITS[figure.unit] / 10**figure.places
                slack = min(half_digit, abs(exact) * ROUNDING)
            if abs(figure.exact - exact) <= slack:
                return True
            if figure.may_be_negative and abs(-figure.exact - exact) <= slack:
                return True
        return False


def evidence_from(figures, scale=""):
    """The Evidence in a quote's figures. `scale` is the unit of those written without one; None = not known."""
    amounts, years, days = set(), set(), set()
    for figure in figures:
        if figure.kind == "year":
            years.add(figure.name)
        elif figure.kind == "day":
            days.add(figure.name)
        elif figure.unit == "%":
            amounts.add((figure.value, "%"))
        elif figure.unit:
            amounts.add((figure.exact, ""))
        elif scale is not None:
            amounts.add((figure.value * UNITS[scale], ""))
    return Evidence(frozenset(amounts), frozenset(years), frozenset(days))


def clip(text, max_words):
    """The text on one line, cut to about `max_words` words, never inside a number or before its unit."""
    words = text.split()
    line = " ".join(words)
    if len(words) <= max_words:
        return line
    cut = len(" ".join(words[:max_words]))
    for match in _FIGURE.finditer(line):
        if match.start() < cut < match.end():
            cut = match.end()
    return line[:cut] + ("\u2026" if cut < len(line) else "")


def figure_start(text, place):
    """`place`, or the start of the number it's inside, with its sign and currency."""
    for match in _FIGURE.finditer(text):
        if match.start() < place < match.end():
            return match.start()
    return place
