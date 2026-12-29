"""Read the numbers in a text by what they mean: amounts (with a sign, a unit and what they count), years and days.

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
_SYMBOL = r"(?:US|HK|NT|[CAR])?\$|[\u20ac\u00a3\u00a5\u20a6]"
_FIGURE = re.compile(
    r"(?P<minus>(?<![\w)\]])[-\u2010-\u2013\u2212])?"
    rf"(?:(?P<currency>{_SYMBOL})\s*(?P<minus2>[-\u2010-\u2013\u2212])?)?"
    rf"(?P<open>\(\s*(?:(?P<inner>{_SYMBOL})\s*)?)?"
    rf"(?P<number>{_NUMBER})"
    r"(?P<close>\s*\))?"
    r"(?:\s*(?P<unit>thousand|million|billion|trillion|percent|%)|(?P<letter>bn|mn|[kmbt])\b)?"
    r"(?P<late_close>\s*\))?",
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
# What an amount counts, from the words after it
_CURRENCY_WORD = re.compile(r"\s*(?:u\.?s\.?\s+)?(dollar|euro|pound|yen|naira)s?\b", re.IGNORECASE)
_CURRENCY_OF_WORD = {"dollar": "$", "euro": "\u20ac", "pound": "\u00a3", "yen": "\u00a5", "naira": "\u20a6"}
_COUNTED = re.compile(
    r"\s*(?:(?:common|ordinary|treasury|diluted|outstanding|regular|full-time|retail|new|additional|total)\s+){0,2}"
    r"(shares|employees|people|workers|stores|countries|customers|locations|products|patents|units)\b",
    re.IGNORECASE,
)

# "Net income (loss)" and "gain or loss" name both possibilities, so they say nothing about the sign
_BOTH_WAYS = re.compile(
    r"\(\s*(?:loss(?:es)?|expenses?|decrease|deficit|used(?: in)?|outflows?)\s*\)"
    r"|\b(?:gains?|profits?|income|earnings)\s*(?:and|or|/)\s*\(?loss(?:es)?\b\)?",
    re.IGNORECASE,
)
_OTHER_NAME = re.compile(r"\(\s*(?:income|gains?|profits?|earnings|benefit|increase)\s*\)", re.IGNORECASE)  # "Loss (income)"
# Words that give the amount near them a minus. "Net loss was $416 million" says -416 million...
_LOSS = re.compile(
    r"(?<![(/])(?<!\bor )(?<!\band )(?<!credit )(?<!loan )\bloss\b(?!\s*(?:\)|/|or\b|reserves?|ratio|allowance|contingenc|provision))"
    r"|\b(?:net|operating|pre-?tax|comprehensive) losses\b|\b(?:lost|deficit|negative)\b",
    re.IGNORECASE,
)
# ...but reports write "Cash used" and "Interest expense" both with a minus and without, so these allow either
_OUTGOING = re.compile(
    r"\b(?:loss(?:es)?|used|outflows?|paid|payments?|spent|repurchase\w*|purchases?|dividends?|expenses?|costs?|charges?"
    r"|provision|tax(?:es)?(?! benefit)|decreas\w*|declin\w*|fell|fall\w*|down|drop\w*|reduc\w*|lower\w*|shr[aiu]nk)\b",
    re.IGNORECASE,
)
# "Income before taxes" is not money going out
_BEFORE_COSTS = re.compile(r"\b(?:before|after|excluding|net of|less)\b[^,;.\d]*", re.IGNORECASE)
_LOSS_AFTER = re.compile(r"\s*(?:dollars?\s+)?(?:(?:net|operating)\s+)?(?:loss|deficit)\b", re.IGNORECASE)
_OUTGOING_AFTER = re.compile(
    r"\s*(?:dollars?\s+)?(?:in\s+)?(?:losses|decrease|decline|drop|outflow|lower|less|expense|charge|payment)\b", re.IGNORECASE
)
# Where another statement begins, so that a loss before it says nothing about an amount after it
_NEW_CLAUSE = re.compile(
    r"[.;!?]\s|\b(?:while|but|although|whereas|and)\s+(?=[a-z(])"
    # but not in "a loss on sales" or "a loss from the assets"
    r"|(?<!\bin )(?<!\bof )(?<!\bon )(?<!\bfor )(?<!\bfrom )(?<!\bthe )(?<!\bnet )\b(?:net )?(?:income|sales|revenues?|profits?|earnings|assets)\b",
    re.IGNORECASE,
)
# "a loss of $5 million in 2026 and $4 million in 2025": only words like these keep the loss going
_CONNECTING = re.compile(
    r"(?:in|and|or|to|from|of|versus|vs|compared|with|than|for|the|years?|fiscal|respectively|about|approximately|dollars?"
    r"|euros?|at|end|ended|was|were|a|per|share)\b|[^a-z]+",
    re.IGNORECASE,
)
# "Net income was ($416 million)", as opposed to a remark: "sales rose 6% ($5 million)"
_BEFORE_VALUE = re.compile(r"(?:\b(?:was|were|is|are|of|to|at|by|from|and|totall?ed)|:)\s*$", re.IGNORECASE)


class Figure(NamedTuple):
    """One number in a text."""

    kind: str  # "amount", "year" or "day"
    value: Decimal  # with its sign, before the unit
    unit: str = ""  # "", "%", "thousand", "million"...
    places: int = 0  # digits after the decimal point
    name: str = ""  # what a year or day is compared by, such as "2026" or "sep 26"
    measure: str = ""  # what it counts: "$" or another currency, "shares", "things", or "" if it doesn't say
    start: int = 0
    end: int = 0
    either_sign: bool = False  # the words around it leave open whether it's written with a minus

    @property
    def has_currency(self):
        """Whether it's an amount of money, as written."""
        return self.measure not in ("", "shares", "things")

    def signed_values(self, scale=""):
        """The value in full (416.2 million is 416200000), or both signs of it if either could be meant."""
        exact = self.value * UNITS.get(self.unit or scale, 1)
        return {exact, -exact} if self.either_sign else {exact}


def read_figures(text, in_table=False):
    """Every number in the text, in order. The name "10-K" doesn't count.

    `in_table` is for a line of a table, where "(2026)" is an amount and not a year.
    """
    if not any(letter.isdigit() for letter in text):
        return []  # most lines of a report
    text = _FORM_NAME.sub(lambda name: " " * len(name[0]), text)
    figures, previous_end, sign = [], 0, ""
    for match in _FIGURE.finditer(text):
        figure = _figure(match, text, in_table)
        if figure.kind == "amount":
            sign = _sign_from_words(text[previous_end : match.start()], text[match.end() : match.end() + 60], sign)
            previous_end = match.end()
            if sign == "loss" and figure.value > 0:
                figure = figure._replace(value=-figure.value)
            elif sign == "either" and figure.value > 0:
                figure = figure._replace(either_sign=True)
        figures.append(figure)
    return figures


def _sign_from_words(before, after, previous):
    """"loss", "either" or "" for an amount, from the words between it and the last amount, and just after it."""
    if _LOSS_AFTER.match(after):
        return "loss"
    before = _BOTH_WAYS.sub(" income ", _OTHER_NAME.sub(" ", before))
    if _LOSS.search(_last_clause(before)):
        return "loss"
    if _OUTGOING.search(_last_clause(_BEFORE_COSTS.sub("", before))) or _OUTGOING_AFTER.match(after):
        return "either"
    return previous if not _CONNECTING.sub("", before).strip() else ""


def _last_clause(text):
    """The part of the text after the last place a new statement begins."""
    starts = [new_clause.start() + 1 for new_clause in _NEW_CLAUSE.finditer(text)]
    return text[starts[-1] :] if starts else text


def _figure(match, text, in_table):
    """The Figure for one regex match, with only the signs written on the number itself."""
    number = match["number"]
    after = text[match.end() : match.end() + 60]
    lead = text[max(match.start() - 40, 0) : match.start()]
    unit = (match["unit"] or "").lower().replace("percent", "%") or _LETTER_UNITS.get((match["letter"] or "").lower(), "")
    symbol = (match["currency"] or match["inner"] or "").upper().replace("US$", "$")
    has_minus = bool(match["minus"] or match["minus2"])
    in_brackets = bool(match["open"] and match["close"])
    around_unit = bool(match["open"] and match["late_close"] and not match["close"])

    if number.isdigit() and not (unit or symbol or has_minus or (in_table and in_brackets)):
        # Up to the number itself, so that "(2026)" counts as after a bracket
        up_to_number = text[max(match.start("number") - 40, 0) : match.start("number")]
        month = _AFTER_MONTH.search(up_to_number)
        if month and len(number) <= 2:
            name = f"{month[1][:3].lower()} {int(number)}"
            return Figure("day", Decimal(number), name=name, start=match.start(), end=match.end())
        if _YEAR.fullmatch(number) and _BEFORE_YEAR.search(up_to_number) and not _counts(after):
            return Figure("year", Decimal(number), name=number, start=match.start(), end=match.end())

    value = Decimal(number.replace(",", ""))
    # Accountants write a negative number in brackets: "$(416) million", or "was ($416 million)"
    if has_minus or in_brackets or (around_unit and unit != "%" and (in_table or _BEFORE_VALUE.search(lead))):
        value = -value
    measure = symbol or ("" if unit == "%" else _counts(after))
    places = len(number.partition(".")[2])
    return Figure("amount", value, unit, places, measure=measure, start=match.start(), end=match.end())


def currency_named(text):
    """The first currency a table's heading names: "$" for "(in millions of U.S. dollars)", or ""."""
    symbol = re.search(_SYMBOL, text, re.IGNORECASE)
    if symbol:
        return symbol[0].upper().replace("US$", "$")
    word = re.search(r"(?<!canadian )(?<!australian )(?<!hong kong )\b(dollar|euro|pound|yen|naira)s?\b", text, re.IGNORECASE)
    return _CURRENCY_OF_WORD[word[1].lower()] if word else ""


def _counts(after):
    """What an amount counts, from the words after it: "$", "shares", "things" or ""."""
    currency = _CURRENCY_WORD.match(after)
    if currency:
        return _CURRENCY_OF_WORD[currency[1].lower()]
    counted = _COUNTED.match(after)
    return "" if not counted else "shares" if counted[1].lower() == "shares" else "things"


class Evidence(NamedTuple):
    """The numbers that quotes prove: what an answer may use."""

    amounts: frozenset = frozenset()  # (value in full, "%" or "", measure)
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
            return figure.name in self.years or (figure.value, "", "") in self.amounts
        percent = "%" if figure.unit == "%" else ""
        for exact, unit, measure in self.amounts:
            if unit != percent or (measure and figure.measure and measure != figure.measure):
                continue
            slack = 0
            if figure.unit in UNITS and figure.unit:  # "416" alone is never a rounding
                # Half of the last digit shown: 0.05 billion for "416.2 billion"
                half_digit = Decimal("0.5") * UNITS[figure.unit] / 10**figure.places
                slack = min(half_digit, abs(exact) * ROUNDING)
            if any(abs(value - exact) <= slack for value in figure.signed_values()):
                return True
        return False


def evidence_from(figures, scale="", measure=""):
    """The Evidence in a quote's figures.

    `scale` and `measure` are for those written without a unit; a scale of None means it isn't known.
    """
    amounts, years, days = set(), set(), set()
    for figure in figures:
        if figure.kind == "year":
            years.add(figure.name)
        elif figure.kind == "day":
            days.add(figure.name)
        elif figure.unit:
            percent = "%" if figure.unit == "%" else ""
            amounts |= {(value, percent, figure.measure) for value in figure.signed_values()}
        elif scale is not None:
            amounts |= {(value, "", figure.measure or measure) for value in figure.signed_values(scale)}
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
