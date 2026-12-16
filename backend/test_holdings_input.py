import pytest

from holdings_input import MAX_HOLDINGS, holdings_from_body
from portfolio import DEMO_HOLDINGS


def test_no_holdings_means_the_demo_portfolio():
    assert holdings_from_body(None) == list(DEMO_HOLDINGS)


def test_demo_list_is_a_copy():
    holdings = holdings_from_body(None)
    holdings.clear()
    assert DEMO_HOLDINGS


def test_visitor_holdings_are_parsed():
    holdings = holdings_from_body([{"ticker": " tsla ", "shares": "3", "avg_cost": 210.5}])
    assert [(h.ticker, h.shares, h.avg_cost) for h in holdings] == [("TSLA", 3.0, 210.5)]


def test_up_to_the_limit_is_fine():
    data = [{"ticker": f"T{chr(65 + i // 26)}{chr(65 + i % 26)}", "shares": 1, "avg_cost": 1} for i in range(MAX_HOLDINGS)]
    assert len(holdings_from_body(data)) == MAX_HOLDINGS


def test_too_many_holdings():
    data = [{"ticker": "AAPL", "shares": 1, "avg_cost": 1}] * (MAX_HOLDINGS + 1)
    with pytest.raises(ValueError, match=f"up to {MAX_HOLDINGS}"):
        holdings_from_body(data)


@pytest.mark.parametrize("ticker", ["AA PL", "<script>", "TOOLONGTICKER123", "A/B"])
def test_tickers_must_look_like_tickers(ticker):
    """parse_holdings only uppercases; the visitor's text must also be a valid ticker."""
    with pytest.raises(ValueError, match="isn't a valid ticker"):
        holdings_from_body([{"ticker": ticker, "shares": 1, "avg_cost": 1}])


@pytest.mark.parametrize(
    "data, message",
    [
        ([], "non-empty"),
        ("AAPL", "non-empty"),
        ([{"ticker": "AAPL", "shares": 0, "avg_cost": 1}], "more than 0"),
        ([{"ticker": "AAPL", "shares": 1, "avg_cost": -1}], "negative"),
        ([{"ticker": "AAPL", "shares": "lots", "avg_cost": 1}], "numbers"),
        ([{"ticker": "AAPL", "shares": 1, "avg_cost": 1}, {"ticker": "aapl", "shares": 2, "avg_cost": 1}], "more than once"),
    ],
)
def test_parse_holdings_errors_come_through(data, message):
    with pytest.raises(ValueError, match=message):
        holdings_from_body(data)
