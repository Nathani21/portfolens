import time

import pytest

from filings import Section
from report_search import (
    LONGEST_LINE,
    PASSAGE_WORDS,
    best_passages,
    split_passages,
    stem,
    stems,
)


def filler(count, word="filler"):
    """`count` words that match no question."""
    return " ".join([word] * count)


REPORT = [
    Section("1", "Business", f"We design shoes.\nWe sell to shops. {filler(200)}\nOur competitors include Shoeco. {filler(200)}"),
    Section("1A", "Risk Factors", f"A supplier could fail. {filler(200)}\nA cyber attack could stop sales. {filler(200)}"),
    Section("7", "Management's Discussion and Analysis", f"Net sales increased 6%. {filler(200)}"),
]


@pytest.mark.parametrize(
    "word, expected",
    [("risks", "risk"), ("companies", "company"), ("sales", "sale"), ("business", "business"), ("gas", "gas"),
     ("analysis", "analysis"), ("ties", "tie"), ("status", "status"), ("losses", "loss"), ("taxes", "tax")],
)
def test_stem(word, expected):
    assert stem(word) == expected


def test_stems_skip_words_that_mean_nothing():
    assert stems("What are the biggest RISKS for the company?") == ["risk"]


def test_passages_keep_every_word_in_order_and_stay_in_their_section():
    passages = split_passages(REPORT)
    for section in REPORT:
        mine = [p.text for p in passages if p.section == section.title]
        assert " ".join(mine).split() == section.text.split()
    assert max(len(p.text.split()) for p in passages) <= PASSAGE_WORDS + LONGEST_LINE


@pytest.mark.parametrize("line", ["One short sentence here. " * 500, filler(2_000)])
def test_a_very_long_line_is_split(line):
    passages = split_passages([Section("", "Full report", line)])
    assert max(len(p.text.split()) for p in passages) <= PASSAGE_WORDS * 2
    assert " ".join(p.text for p in passages).split() == line.split()


@pytest.mark.parametrize(
    "question, expected",
    [
        ("Who are its competitors?", "Shoeco"),
        ("What could happen with suppliers?", "supplier could fail"),
        ("Did revenue go up?", "Net sales increased"),  # people say revenue, this report says net sales
        ("Is hacking a cyber threat?", "cyber attack"),
    ],
)
def test_finds_the_right_passage(question, expected):
    assert expected in best_passages(question, split_passages(REPORT), 1)[0].text


def test_a_question_about_a_section_prefers_that_section():
    risk = Section("1A", "Risk Factors", f"Our risk is weather. {filler(100)}")
    other = Section("1", "Business", f"We take a risk sometimes. {filler(100)}")
    best = best_passages("What are the biggest risks?", split_passages([other, risk]), 1)
    assert best[0].section == "Risk Factors"


def test_results_are_best_first_and_limited():
    sections = [Section("1", "Business", "\n".join(f"{filler(i, 'shoes')} part{i} {filler(200)}" for i in range(1, 6)))]
    found = best_passages("shoes", split_passages(sections), 3)
    assert [p.text.split()[-201] for p in found] == ["part5", "part4", "part3"]


@pytest.mark.parametrize("question", ["What is the company?", "volcanoes", "???"])
def test_nothing_to_find(question):
    assert best_passages(question, split_passages(REPORT), 5) == []


def test_an_empty_report():
    assert best_passages("risks", split_passages([Section("", "Full report", "")]), 5) == []


def test_a_huge_report_is_searched_quickly():
    """JPMorgan's has about 175,000 words, and the free server has a tenth of a CPU."""
    line = f"The Firm has credit risk and market risk in millions 1,234. {filler(40)}"
    started = time.perf_counter()
    best_passages("What are the risks?", split_passages([Section("", "Full report", "\n".join([line] * 3_500))]), 8)
    assert time.perf_counter() - started < 3


@pytest.mark.parametrize("question", ["What was the loss?", "What were the losses?"])
def test_loss_and_losses_find_the_same_passage(question):
    passages = split_passages([Section("7", "Results", "Net loss was $10 million.")])
    assert best_passages(question, passages, 1) == passages
