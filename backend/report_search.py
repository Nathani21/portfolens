"""Find the passages of an annual report that best match a question.

Plain keyword search (the BM25 formula search engines use), with no AI and no
database: a big report has 180,000 words, but a free AI model only reads a page
or two quickly. Pure logic.
"""

import math
import re
from collections import Counter
from typing import NamedTuple

from report_tables import TableHeading, is_prose, next_heading

PASSAGE_WORDS = 170  # roughly one long paragraph
MAX_TABLE_PASSAGES = 20  # how far back to look for a table's heading
LONGEST_LINE = 300  # words; longer paragraphs are split between sentences
TITLE_BONUS = 2.0  # for passages in a section whose title is about the question
SYNONYM_WEIGHT = 0.5  # compared with a word the visitor really used

_WORD = re.compile(r"[a-z0-9]+")
_SENTENCE_END = re.compile(r"(?<=[.!?;])\s+")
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


class Passage(NamedTuple):
    """A piece of a report, and the title of the section it's in."""

    section: str
    text: str
    heading: TableHeading = TableHeading()  # of the table it starts in the middle of, if any


def stem(word):
    """A word without its plural ending, so "risks" matches "risk". Simple on purpose."""
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if word.endswith(("sses", "xes", "ches", "shes")):  # losses, taxes, branches
        return word[:-2]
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
        for line in section.text.split("\n"):
            for piece in _short_pieces(line):
                lines.append(piece)
                count += len(piece.split())
                if count >= PASSAGE_WORDS:
                    passages.append(Passage(section.title, "\n".join(lines)))
                    lines, count = [], 0
        if lines:
            passages.append(Passage(section.title, "\n".join(lines)))
    return passages


def with_heading(passages, i):
    """passages[i] with the heading of the table it starts in the middle of, if any.

    Only done for the passages we use: a big report has a thousand, and reading them all is slow.
    """
    lines, first = [], i
    # Back to the last paragraph, which is where the table must have started after
    while not any(is_prose(line) for line in lines) and first > 0 and passages[first - 1].section == passages[i].section:
        if i - first == MAX_TABLE_PASSAGES:
            break
        first -= 1
        lines = passages[first].text.split("\n") + lines
    # If we stopped early, the unit isn't known until a heading gives one
    found_start = first == 0 or passages[first - 1].section != passages[i].section or any(map(is_prose, lines))
    heading = TableHeading(is_unsure=not found_start)
    for line in lines:
        heading = next_heading(heading, line)
    return passages[i]._replace(heading=heading)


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
    return [with_heading(passages, i) for i in ranked[:limit]]
