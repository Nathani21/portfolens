"""Holdings sent by the visitor's browser ("bring your own stocks").

Portfolens keeps no accounts: the browser stores the visitor's holdings and
sends them with each request. This module checks them; nothing is saved.
When no holdings are sent, the demo portfolio is used, so the site works
for visitors who haven't added any.
"""

from portfolio import DEMO_HOLDINGS, parse_holdings
from prices import InvalidTicker, clean_ticker

MAX_HOLDINGS = 50


def holdings_from_body(data):
    """The visitor's holdings, or the demo ones when `data` is None.

    Raises ValueError with a message that can be shown to the visitor.
    """
    if data is None:
        return list(DEMO_HOLDINGS)
    if isinstance(data, list) and len(data) > MAX_HOLDINGS:
        raise ValueError(f"Portfolens handles up to {MAX_HOLDINGS} holdings.")
    holdings = parse_holdings(data)
    for holding in holdings:
        try:
            clean_ticker(holding.ticker)
        except InvalidTicker as error:
            raise ValueError(str(error)) from None
    return holdings
