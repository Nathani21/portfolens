"""Annual reports from EDGAR, the US Securities and Exchange Commission's public database.

A provider module, like prices.py: this is where the network calls to the SEC are.
Free and without a key, but the SEC asks every program to say who runs it, with a
contact email, and to stay at or under 10 requests a second.
https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data
"""

import http.client
import json
import logging
import re
import threading
import time
import urllib.error
import urllib.request
import zlib
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from typing import NamedTuple

from filings import Section, read_report
from prices import TTLCache

logger = logging.getLogger(__name__)

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
FILINGS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
DOCUMENT_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{folder}/{document}"

# When a company changes its legal structure, the SEC can give it a new number,
# and its older reports stay under the old one. New number -> old number.
PREDECESSORS = {
    2115436: 34088,  # ExxonMobil Holdings Corp replaced Exxon Mobil Corp on 1 July 2026
}

DAY = 24 * 60 * 60
GAP_S = 0.2  # between requests: 5 a second, half of what the SEC allows
READ_TIMEOUT_S = 15  # for each wait on the network
DOWNLOAD_TIMEOUT_S = 60  # for one whole file
MAX_BYTES = 25_000_000  # unpacked; the largest banks' reports are around half of this
_CHUNK = 65_536

# The free server has 512 MB of memory and a tenth of a CPU, so it reads one
# report at a time and keeps only a few.
MAX_REPORTS = 6
MAX_WAITING = 5
WAIT_S = 20  # how long a visitor waits before being told to try again

_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(\.[A-Za-z0-9\-]+)+")
_ACCESSION = re.compile(r"\d{10}-\d{2}-\d{6}")
_DOCUMENT = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.\-]*")


class ReportError(Exception):
    """We can't show the report. The message is safe to show to visitors."""


class ReportNotFound(ReportError):
    """The SEC has no such company, or no annual report we can read."""


class ReportNotReady(ReportError):
    """Still being read, or too many are waiting. Trying again later will help."""


class Company(NamedTuple):
    """A company as the SEC knows it. `cik` is its SEC number."""

    ticker: str
    name: str
    cik: int


class Report(NamedTuple):
    """A company's latest annual report. The dates are YYYY-MM-DD text."""

    company: Company
    period_end: str
    filed: str
    url: str
    sections: list[Section]


def contact_from_env(value):
    """The contact email for the SEC, or None (reports are off). Also keeps line breaks out of the header."""
    value = (value or "").strip()
    return value if _EMAIL.fullmatch(value) else None


def get_bytes(url, headers):
    """Download a file, unpacking gzip. Raises ReportError with a safe message."""
    request = urllib.request.Request(url, headers={**headers, "Accept-Encoding": "gzip"})
    deadline = time.monotonic() + DOWNLOAD_TIMEOUT_S
    try:
        with urllib.request.urlopen(request, timeout=READ_TIMEOUT_S) as response:
            packed = response.headers.get("Content-Encoding", "").lower() == "gzip"
            unpack = zlib.decompressobj(wbits=31) if packed else None
            chunks, size = [], 0
            # read1 returns after each piece that arrives; read would wait for a full
            # chunk, so a slow trickle could keep it from ever checking the deadline.
            while chunk := response.read1(_CHUNK):
                if time.monotonic() > deadline:
                    raise ReportError("The SEC's website is too slow right now. Try again later.")
                # One byte over the limit is enough to know it's too big
                data = unpack.decompress(chunk, MAX_BYTES - size + 1) if unpack else chunk
                size += len(data)
                if size > MAX_BYTES:
                    raise ReportError("This company's report is too big for Portfolens to read.")
                chunks.append(data)
            if response.length or (unpack and not unpack.eof):  # it ended before the promised size
                raise ReportError("The report didn't download completely. Try again.")
            return b"".join(chunks)
    except urllib.error.HTTPError as error:
        logger.warning("SEC request failed: HTTP %s for %s", error.code, url)
        if error.code == 404:
            raise ReportNotFound("The SEC doesn't have that file.") from None
        if error.code in (403, 429):  # it answers 403 when it doesn't like a program's requests
            raise ReportError("The SEC's website isn't accepting our requests right now. Try again later.") from None
        raise ReportError("The SEC's website returned an error. Try again later.") from None
    except (OSError, http.client.HTTPException, zlib.error) as error:  # URLError and timeouts are OSErrors
        logger.warning("SEC request failed: %s for %s", type(error).__name__, url)
        raise ReportError("Could not reach the SEC's website. Try again later.") from None


def latest_annual_report(filings):
    """(folder, document, period end, filing date) of the newest 10-K in the SEC's list. Raises ReportNotFound."""
    recent = filings["filings"]["recent"]
    forms = recent["form"]
    for i, form in enumerate(forms):  # newest first
        if form != "10-K":
            continue
        accession, document = recent["accessionNumber"][i], recent["primaryDocument"][i]
        # These become part of a URL, so check them even though the SEC sent them
        if _ACCESSION.fullmatch(accession) and _DOCUMENT.fullmatch(document):
            return accession.replace("-", ""), document, recent["reportDate"][i], recent["filingDate"][i]
    if "20-F" in forms or "40-F" in forms:
        raise ReportNotFound("This is a foreign company with a different kind of report. Portfolens can't read those yet.")
    raise ReportNotFound(
        "The SEC has no recent annual report (10-K) under this company's current registration. "
        "That can happen when a company is new or has changed its legal structure."
    )


class Edgar:
    """Finds and reads annual reports. Each one is read in the background and kept for a day."""

    def __init__(self, contact, fetch=get_bytes, clock=time.monotonic, sleep=time.sleep):
        """`fetch(url, headers)` returns bytes; tests pass a fake, and a fake clock and sleep."""
        self._headers = {"User-Agent": f"Portfolens {contact}"}
        self._fetch = fetch
        self._clock = clock
        self._sleep = sleep
        self._next_request = 0.0
        self._companies = TTLCache(DAY, clock, max_entries=1)
        self._reports = TTLCache(DAY, clock, MAX_REPORTS)
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="reports")
        self._loading = {}  # ticker -> Future
        self._lock = threading.Lock()

    def report(self, ticker, wait_s=WAIT_S):
        """The Report for a ticker. Raises ReportNotReady if reading it takes longer than `wait_s`.

        Reading carries on in the background then, so a later call gets the report.
        """
        ticker = ticker.replace(".", "-")  # the SEC writes BRK-B, others BRK.B
        with self._lock:
            report = self._reports.get(ticker)
            if report is not None:
                return report
            future = self._loading.get(ticker)
            if future is None:
                if len(self._loading) >= MAX_WAITING:
                    raise ReportNotReady("Portfolens is busy reading other reports. Try again in a minute.")
                future = self._loading[ticker] = self._worker.submit(self._load, ticker)
        try:
            return future.result(timeout=wait_s)
        except FutureTimeout:
            raise ReportNotReady("Still reading this report. Try again in a few seconds.") from None

    def _load(self, ticker):
        """Find, download and split up the report, on the worker thread."""
        try:
            report = self._read(ticker)
            self._reports.set(ticker, report)
            return report
        except ReportError:
            raise
        except Exception:  # the SEC changed something, or our reading has a bug
            logger.exception("Reading the report for %s failed", ticker)
            raise ReportError("Portfolens couldn't read this company's report.") from None
        finally:
            with self._lock:  # after the cache is filled, so nobody starts it again
                self._loading.pop(ticker, None)

    def _read(self, ticker):
        """The Report, straight from the SEC."""
        company = self._company(ticker)
        cik = company.cik
        try:
            found = self._latest(cik)
        except ReportNotFound:
            if cik not in PREDECESSORS:
                raise
            cik = PREDECESSORS[cik]
            found = self._latest(cik)
        folder, document, period_end, filed = found
        url = DOCUMENT_URL.format(cik=cik, folder=folder, document=document)
        page = self._get(url).decode("utf-8", "replace")
        return Report(company, period_end, filed, url, read_report(page))

    def _latest(self, cik):
        """latest_annual_report() for one SEC number."""
        return latest_annual_report(json.loads(self._get(FILINGS_URL.format(cik=cik))))

    def _company(self, ticker):
        """Look a ticker up in the SEC's list, which is kept for a day."""
        companies = self._companies.get("all")
        if companies is None:
            rows = json.loads(self._get(TICKERS_URL)).values()
            companies = {row["ticker"]: Company(row["ticker"], row["title"], int(row["cik_str"])) for row in rows}
            self._companies.set("all", companies)
        if ticker not in companies:
            raise ReportNotFound(f"{ticker} isn't in the SEC's list of companies. Portfolens only has US reports.")
        return companies[ticker]

    def _get(self, url):
        """Fetch from the SEC, never faster than GAP_S. Only the one worker thread calls this."""
        wait = self._next_request - self._clock()
        if wait > 0:
            self._sleep(wait)
        self._next_request = self._clock() + GAP_S
        return self._fetch(url, self._headers)
