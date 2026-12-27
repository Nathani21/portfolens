"""Find the passages of an annual report that best match a question.

Plain keyword search (the BM25 formula search engines use), with no AI and no
database: a big report has 180,000 words, but a free AI model only reads a page
or two quickly. Pure logic.
"""

import math
import re
from collections import Counter
from typing import NamedTuple

PASSAGE_WORDS = 170  # roughly one long paragraph
LONGEST_LINE = 300  # words; longer paragraphs are split between sentences
TITLE_BONUS = 2.0  # for passages in a section whose title is about the question
SYNONYM_WEIGHT = 0.5  # compared with a word the visitor really used

_WORD = re.compile(r"[a-z0-9]+")
_SENTENCE_END = re.compile(r"(?<=[.!?;])\s+")
# "(In millions, except per-share amounts)", "Dollars in millions", "(millions of dollars)"
_SCALE = re.compile(
    r"(?:^|[(,$]\s*|\b(?:dollars|amounts) )in (thousand|million|billion)s\b"
    r"|\((thousand|million|billion)s of (?:u\.s\. )?dollars",
    re.IGNORECASE,
)
_YEAR = re.compile(r"\b(?:19|20)\d\d\b")
PROSE_WORDS = 25  # a line this long that ends in a full stop is a paragraph, not part of a table
_STOP_WORDS = frozenset(
    re.findall(
        r"\w+",
        """
        a about all am an and any are as at be been but by can company could did do does for from give had has
        have how i if in into is it its know main make many me most much my of on or our report say show should
        so tell than that the their them there these they this to up us was we were what when where which who
        why will with would year you your biggest big best worst
        """,
    )
)
# What people ask -> what reports say. Both sides are in stem() form.
_SYNONYMS = {
    "ai": ("artificial", "intelligence"),
    "boss": ("executive", "officer"),
    "ceo": ("chief", "executive", "officer"),
    "competitor": ("competition", "compete", "competitive"),
    "debt": ("borrowing", "note", "term"),
    "earn": ("income", "revenue", "sale"),
    "earning": ("income", "net"),
    "employee": ("people", "workforce", "talent"),
    "grow": ("growth", "increase", "increased"),
    "growth": ("increase", "increased", "grew"),
    "lawsuit": ("legal", "proceeding", "litigation"),
    "loss": ("net", "decrease", "decline"),
    "money": ("revenue", "sale", "income", "cash"),
    "profit": ("income", "margin", "operating"),
    "revenue": ("sale", "net"),
    "risk": ("adversely", "harm", "uncertainty"),
    "sale": ("revenue", "net"),
    "staff": ("employee", "people", "workforce"),
    "supplier": ("supply", "manufacturing", "outsourcing"),
    "worker": ("employee", "people", "workforce"),
}


class TableHeading(NamedTuple):
    """What a table's heading says about the rows below it. Rows make no sense without it."""

    scale: str = ""  # "million" if its figures are in millions
    has_exceptions: bool = False  # "in millions, except per-share amounts"
    columns: str = ""  # the line with the years, such as "Years ended 2026 2025 2024"


class Passage(NamedTuple):
    """A piece of a report, and the title of the section it's in."""

    section: str
    text: str
    heading: TableHeading = TableHeading()  # of the table it starts in the middle of, if any


def next_heading(heading, line):
    """The table heading that holds after `line`, given the one before it."""
    if line.endswith(".") and len(line.split()) >= PROSE_WORDS:
        heading = TableHeading()  # a paragraph ends the table
    scale = _SCALE.search(line)
    if scale:
        word = (scale[1] or scale[2]).lower()
        # A new table, so the last one's years no longer hold
        heading = TableHeading(word, "except" in line.lower() or "per share" in line.lower())
    if len(set(_YEAR.findall(line))) >= 2 and len(line.split()) < PROSE_WORDS:
        heading = heading._replace(columns=line)
    return heading


def stem(word):
    """A word without its plural ending, so "risks" matches "risk". Simple on purpose."""
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def stems(text):
    """Every word of `text` that means something, as stems."""
    return [stem(word) for word in _WORD.findall(text.lower()) if word not in _STOP_WORDS]


def split_passages(sections):
    """The whole report as passages of about PASSAGE_WORDS words. None crosses into another section."""
    passages = []
    for section in sections:
        lines, count = [], 0
        heading = start = TableHeading()
        for line in section.text.split("\n"):
            for piece in _short_pieces(line):
                lines.append(piece)
                count += len(piece.split())
                heading = next_heading(heading, piece)
                if count >= PASSAGE_WORDS:
                    passages.append(Passage(section.title, "\n".join(lines), start))
                    lines, count, start = [], 0, heading
        if lines:
            passages.append(Passage(section.title, "\n".join(lines), start))
    return passages


def _short_pieces(line):
    """The line itself, or pieces of it between sentences if it's very long."""
    if len(line.split()) <= LONGEST_LINE:
        return [line]
    pieces, current, count = [], [], 0
    for sentence in _SENTENCE_END.split(line):
        words = sentence.split()
        # A "sentence" with no full stops, such as a huge table row, is cut by length
        for start in range(0, len(words), PASSAGE_WORDS):
            part = words[start : start + PASSAGE_WORDS]
            if current and count + len(part) > PASSAGE_WORDS:
                pieces.append(" ".join(current))
                current, count = [], 0
            current += part
            count += len(part)
    if current:
        pieces.append(" ".join(current))
    return pieces


def best_passages(question, passages, limit):
    """Up to `limit` passages that match the question, best first. Empty if none do."""
    asked = set(stems(question))
    weights = {word: 1.0 for word in asked}
    for word in asked:
        for other in _SYNONYMS.get(word, ()):
            weights.setdefault(other, SYNONYM_WEIGHT)
    if not weights or not passages:
        return []

    counts, lengths, containing = [], [], Counter()
    for passage in passages:
        words = stems(passage.text)
        found = Counter(word for word in words if word in weights)
        counts.append(found)
        lengths.append(len(words))
        containing.update(found.keys())
    average = sum(lengths) / len(lengths) or 1

    def score(i):
        """BM25: rare words count more, repeats count less and less, long passages don't win by length."""
        total = 0.0
        for word, times in counts[i].items():
            rarity = math.log(1 + (len(passages) - containing[word] + 0.5) / (containing[word] + 0.5))
            total += weights[word] * rarity * times * 2.2 / (times + 1.2 * (0.5 + 0.5 * lengths[i] / average))
        if total and asked & set(stems(passages[i].section)):
            total += TITLE_BONUS
        return total

    scores = [score(i) for i in range(len(passages))]
    ranked = sorted((i for i, value in enumerate(scores) if value > 0), key=lambda i: -scores[i])
    return [passages[i] for i in ranked[:limit]]
