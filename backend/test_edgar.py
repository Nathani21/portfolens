import gzip
import http.server
import json
import socket
import threading
import time

import pytest

import edgar
from edgar import (
    DOCUMENT_URL,
    FILINGS_URL,
    TICKERS_URL,
    Edgar,
    ReportError,
    ReportNotFound,
    ReportNotReady,
    contact_from_env,
    get_bytes,
    latest_annual_report,
)

TICKERS = {
    "0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."},
    "1": {"cik_str": 1067983, "ticker": "BRK-B", "title": "BERKSHIRE HATHAWAY INC"},
}
PAGE = "".join(
    f"<p>Item {heading}</p><p>{'text ' * 50}</p>" for heading in ("1. Business", "1A. Risk Factors", "2. Properties")
)


def filings(*forms):
    """The SEC's list of a company's filings, newest first."""
    count = len(forms)
    return {
        "filings": {
            "recent": {
                "form": list(forms),
                "accessionNumber": [f"0000320193-26-{i:06d}" for i in range(count)],
                "primaryDocument": [f"doc{i}.htm" for i in range(count)],
                "reportDate": ["2026-09-26"] * count,
                "filingDate": ["2026-11-03"] * count,
            }
        }
    }


class FakeSec:
    """Answers the three kinds of SEC request and records each one."""

    def __init__(self, forms=("8-K", "10-K", "10-K")):
        """`forms` are the company's filings; set `hold` to make report downloads wait for it."""
        self.forms = forms
        self.calls = []
        self.hold = None
        self.error = None
        self.page = PAGE
        self.concepts = {}  # label -> the SEC's data for it
        self.limits = []  # how long each of these was allowed to take
        self.slow = lambda: None  # called for each, to move a fake clock
        self.concept_calls = []  # kept apart from `calls`, which are for the report itself

    def __call__(self, url, headers, limit_s=None):
        """The bytes for `url`."""
        if "/companyconcept/" in url:
            self.concept_calls.append(url)
            self.limits.append(limit_s)
            self.slow()
            concept = self.concepts.get(url.rsplit("/", 1)[1].removesuffix(".json"))
            if isinstance(concept, Exception):
                raise concept
            if concept is None:
                raise ReportNotFound("The SEC doesn't have that file.")
            return json.dumps(concept).encode()
        self.calls.append((url, headers))
        if self.error:
            raise self.error
        if url == TICKERS_URL:
            return json.dumps(TICKERS).encode()
        if url.startswith("https://data.sec.gov/"):
            return json.dumps(filings(*self.forms)).encode()
        if self.hold:
            self.hold.wait(5)
        return self.page.encode()


def client(sec, **kwargs):
    """An Edgar over the fake SEC that never really sleeps."""
    return Edgar("me@example.com", sec, sleep=lambda seconds: None, **kwargs)


def test_finds_and_reads_the_latest_report():
    sec = FakeSec()
    report = client(sec).report("AAPL")
    assert report.company.name == "Apple Inc."
    assert (report.period_end, report.filed) == ("2026-09-26", "2026-11-03")
    assert report.url == "https://www.sec.gov/Archives/edgar/data/320193/000032019326000001/doc1.htm"
    assert [s.title for s in report.sections] == ["Business", "Risk Factors", "Properties"]
    assert [url for url, _ in sec.calls] == [TICKERS_URL, FILINGS_URL.format(cik=320193), report.url]
    assert "CIK0000320193.json" in sec.calls[1][0]


def test_says_who_we_are_on_every_request():
    sec = FakeSec()
    client(sec).report("AAPL")
    assert {headers["User-Agent"] for _, headers in sec.calls} == {"Portfolens me@example.com"}


def test_a_report_is_kept():
    sec = FakeSec()
    reports = client(sec)
    assert reports.report("AAPL") is reports.report("AAPL")
    assert len(sec.calls) == 3


def test_dots_in_tickers_become_dashes():
    assert client(FakeSec()).report("BRK.B").company.name == "BERKSHIRE HATHAWAY INC"


def test_never_faster_than_the_gap():
    now, waits = [100.0], []

    def sleep(seconds):
        """Move the fake clock instead of waiting."""
        waits.append(seconds)
        now[0] += seconds

    sec = FakeSec()
    Edgar("me@example.com", sec, clock=lambda: now[0], sleep=sleep).report("AAPL")
    requests = len(sec.calls) + len(sec.concept_calls)
    assert requests > 3
    assert waits == [pytest.approx(edgar.GAP_S)] * (requests - 1)  # before every request but the first


@pytest.mark.parametrize(
    "ticker, forms, message",
    [
        ("NOPE", ("10-K",), "isn't in the SEC's list"),
        ("AAPL", ("8-K", "10-Q", "10-K/A"), "no recent annual report"),
        ("AAPL", ("6-K", "20-F"), "foreign company"),
        ("AAPL", (), "no recent annual report"),
    ],
)
def test_no_report_to_show(ticker, forms, message):
    with pytest.raises(ReportNotFound, match=message):
        client(FakeSec(forms)).report(ticker)


class TwoCompanies(FakeSec):
    """A company whose ticker moved to a new SEC number, 320193; its old number is 111."""

    def __call__(self, url, headers, limit_s=None):
        """The old number has a 10-K; the new one has `self.forms`."""
        if url == FILINGS_URL.format(cik=111):
            self.calls.append((url, headers))
            return json.dumps(filings("10-K")).encode()
        return super().__call__(url, headers, limit_s)


@pytest.mark.parametrize("forms, cik", [(("8-K",), 111), (("10-K",), 320193)])
def test_a_company_with_a_new_sec_number(monkeypatch, forms, cik):
    """The old number's report is used only until the new one has its own."""
    monkeypatch.setattr(edgar, "PREDECESSORS", {320193: 111})
    report = client(TwoCompanies(forms)).report("AAPL")
    assert f"/data/{cik}/" in report.url
    assert report.company.name == "Apple Inc."


@pytest.mark.parametrize("field, value", [("primaryDocument", "../../x.htm"), ("accessionNumber", "1/2")])
def test_odd_file_names_never_reach_a_url(field, value):
    data = filings("10-K")
    data["filings"]["recent"][field] = [value]
    with pytest.raises(ReportNotFound):
        latest_annual_report(data)


def test_a_slow_report_is_ready_the_next_time():
    sec = FakeSec()
    sec.hold = threading.Event()
    reports = client(sec)
    with pytest.raises(ReportNotReady, match="Still reading"):
        reports.report("AAPL", wait_s=0.05)
    with pytest.raises(ReportNotReady):
        reports.report("AAPL", wait_s=0.05)  # joins the first one instead of starting again
    sec.hold.set()
    assert reports.report("AAPL", wait_s=5).company.ticker == "AAPL"
    assert len(sec.calls) == 3


def test_too_many_waiting_fails_at_once(monkeypatch):
    monkeypatch.setattr(edgar, "MAX_WAITING", 1)
    sec = FakeSec()
    sec.hold = threading.Event()
    reports = client(sec)
    with pytest.raises(ReportNotReady, match="Still reading"):
        reports.report("AAPL", wait_s=0.05)
    with pytest.raises(ReportNotReady, match="busy"):
        reports.report("BRK.B", wait_s=0.05)
    sec.hold.set()


def test_a_failure_can_be_tried_again():
    sec = FakeSec()
    sec.error = ReportError("Could not reach the SEC's website.")
    reports = client(sec)
    with pytest.raises(ReportError, match="Could not reach"):
        reports.report("AAPL")
    sec.error = None
    assert reports.report("AAPL").company.ticker == "AAPL"


def test_an_unexpected_reply_is_a_clear_error(caplog):
    with pytest.raises(ReportError, match="couldn't read this company's report"):
        client(lambda url, headers, limit_s: b"<html>not json</html>").report("AAPL")
    assert "AAPL" in caplog.text


@pytest.mark.parametrize(
    "value, expected",
    [
        (" me@example.com ", "me@example.com"),
        ("a.b+c@mail.example.co.uk", "a.b+c@mail.example.co.uk"),
        ("", None),
        (None, None),
        ("not an email", None),
        ("me@example.com\r\nX-Evil: 1", None),
    ],
)
def test_contact_from_env(value, expected):
    assert contact_from_env(value) == expected


# --- get_bytes, against a real server on this machine ---

@pytest.fixture
def serve():
    """Start a local server that gives one fixed reply; returns its URL and the headers it got."""
    servers = []

    def start(body, status=200, headers=None):
        """Serve `body` once per request."""
        seen = {}

        class Handler(http.server.BaseHTTPRequestHandler):
            """Replies with the fixed body."""

            def do_GET(self):
                """Record the headers, then reply."""
                seen.update(self.headers.items())
                self.send_response(status)
                for name, value in {"Content-Length": str(len(body)), **(headers or {})}.items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                """Keep the test output quiet."""

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return f"http://127.0.0.1:{server.server_port}/", seen

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def test_get_bytes_unpacks_gzip_and_sends_our_headers(serve):
    url, seen = serve(gzip.compress(b"report " * 50_000), headers={"Content-Encoding": "gzip"})
    assert get_bytes(url, {"User-Agent": "Portfolens me@example.com"}) == b"report " * 50_000
    assert seen["User-Agent"] == "Portfolens me@example.com"


def test_get_bytes_reads_a_chunked_reply():
    """The usual way big sites send compressed pages."""
    packed = gzip.compress(b"report " * 50_000)
    pieces = [packed[i : i + 100] for i in range(0, len(packed), 100)]
    listener = socket.create_server(("127.0.0.1", 0))
    listener.settimeout(5)

    def reply():
        """Send the page in chunks of 100 bytes."""
        conn, _ = listener.accept()
        with conn:
            conn.recv(65536)
            conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Encoding: gzip\r\nTransfer-Encoding: chunked\r\n\r\n")
            conn.sendall(b"".join(b"%x\r\n%b\r\n" % (len(piece), piece) for piece in pieces) + b"0\r\n\r\n")

    threading.Thread(target=reply, daemon=True).start()
    try:
        assert get_bytes(f"http://127.0.0.1:{listener.getsockname()[1]}/", {}) == b"report " * 50_000
    finally:
        listener.close()


def test_get_bytes_without_gzip(serve):
    url, _ = serve(b"plain")
    assert get_bytes(url, {}) == b"plain"


@pytest.mark.parametrize("packed", [True, False])
def test_get_bytes_refuses_huge_files(serve, monkeypatch, packed):
    """Counted after unpacking, because a small file can unpack to a huge one."""
    monkeypatch.setattr(edgar, "MAX_BYTES", 1000)
    body = b"0" * 5_000_000
    url, _ = serve(gzip.compress(body) if packed else body, headers={"Content-Encoding": "gzip"} if packed else None)
    with pytest.raises(ReportError, match="too big"):
        get_bytes(url, {})


@pytest.mark.parametrize(
    "body, headers",
    [
        (gzip.compress(b"report " * 500)[:-20], {"Content-Encoding": "gzip"}),
        (b"half", {"Content-Length": "8"}),
        (b"not gzip", {"Content-Encoding": "gzip"}),
    ],
)
def test_get_bytes_refuses_broken_downloads(serve, monkeypatch, body, headers):
    monkeypatch.setattr(edgar, "READ_TIMEOUT_S", 1)
    url, _ = serve(body, headers=headers)
    with pytest.raises(ReportError):
        get_bytes(url, {})


@pytest.mark.parametrize(
    "status, kind, message",
    [
        (404, ReportNotFound, "doesn't have that file"),
        (403, ReportError, "isn't accepting our requests"),
        (429, ReportError, "isn't accepting our requests"),
        (500, ReportError, "returned an error"),
        (302, ReportError, "returned an error"),  # we only use the SEC's direct addresses
    ],
)
def test_get_bytes_http_errors(serve, caplog, status, kind, message):
    url, _ = serve(b"details", status)
    with pytest.raises(ReportError, match=message) as caught:
        get_bytes(url, {"User-Agent": "Portfolens me@example.com"})
    assert type(caught.value) is kind
    assert str(status) in caplog.text
    assert "me@example.com" not in caplog.text


@pytest.mark.parametrize(
    "start",
    [
        b"HTTP/1.1 200 OK\r\nContent-Length: 1000000\r\n\r\n",  # the data itself
        b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n5;",  # the line with a chunk's size
        b"HTTP/1.1 200 OK\r\nConnection: close\r\nTransfer-Encoding: chunked\r\n\r\n5;",
        b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n",  # no size given, so a cut looks like the end
        b"HTTP/1.1 200 OK\r\nX-Slow: ",  # the headers
        b"HTTP/1.1 200 O",  # the first line
    ],
    ids=["data", "chunk-size", "chunk-size-close", "no-length", "headers", "status-line"],
)
def test_get_bytes_stops_a_slow_trickle_at_the_deadline(monkeypatch, start):
    """Regression: each byte restarted the read timeout, so a trickle could go on for hours."""
    monkeypatch.setattr(edgar, "DOWNLOAD_TIMEOUT_S", 0.3)
    listener = socket.create_server(("127.0.0.1", 0))
    listener.settimeout(5)

    def trickle():
        """Send `start`, then one byte every 20 ms for up to 4 seconds."""
        conn, _ = listener.accept()
        with conn:
            conn.recv(65536)
            conn.sendall(start)
            try:
                for _ in range(200):
                    conn.sendall(b"x")
                    time.sleep(0.02)
            except OSError:
                pass  # the client hung up, as it should

    threading.Thread(target=trickle, daemon=True).start()
    started = time.monotonic()
    try:
        with pytest.raises(ReportError, match="too slow"):
            get_bytes(f"http://127.0.0.1:{listener.getsockname()[1]}/", {})
        assert time.monotonic() - started < 2
    finally:
        listener.close()


def test_get_bytes_when_the_site_is_unreachable(monkeypatch):
    def refuse(*args, **kwargs):
        """Fail like a machine with no network."""
        raise socket.gaierror("no network")

    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    with pytest.raises(ReportError, match="Could not reach"):
        get_bytes("https://www.sec.gov/", {})


def test_every_sec_address_is_https():
    assert all(url.startswith("https://") for url in (TICKERS_URL, FILINGS_URL, DOCUMENT_URL))


# --- key figures ---

NET_INCOME = {
    "units": {
        "USD": [{"start": "2025-09-28", "end": "2026-09-26", "val": 100, "accn": "0000320193-26-000001", "form": "10-K"}]
    }
}


def test_the_reports_key_figures_come_with_it():
    sec = FakeSec()
    sec.concepts["NetIncomeLoss"] = NET_INCOME
    report = client(sec).report("AAPL")
    assert [(figure.name, figure.years) for figure in report.figures] == [("Net income", (("2026-09-26", 100),))]
    assert "https://data.sec.gov/api/xbrl/companyconcept/CIK0000320193/us-gaap/NetIncomeLoss.json" in sec.concept_calls


@pytest.mark.parametrize("problem", [ReportError("Too slow."), {"odd": "reply"}, RuntimeError("a bug")])
def test_a_problem_with_the_figures_never_loses_the_report(problem):
    sec = FakeSec()
    sec.concepts["Revenues"] = problem
    report = client(sec).report("AAPL")
    assert report.figures == ()
    assert len(report.sections) == 3


def test_a_failed_request_for_figures_stops_asking():
    """Otherwise a slow SEC would hold up every other report for minutes."""
    sec = FakeSec()
    sec.concepts["Revenues"] = ReportError("Too slow.")
    client(sec).report("AAPL")
    assert len(sec.concept_calls) == 1


def test_slow_figures_never_hold_up_the_report():
    """Each reply is within its limit, but together they'd take too long."""
    sec, now = FakeSec(), [100.0]

    def four_seconds():
        """Move the fake clock, as a slow reply would."""
        now[0] += 4

    sec.slow = four_seconds
    report = client(sec, clock=lambda: now[0]).report("AAPL")
    assert report.figures == ()
    assert len(report.sections) == 3
    # Each request only gets the time that's left, so none can run past the deadline
    assert sec.limits == pytest.approx([10, 6, 2])


def test_get_bytes_keeps_to_a_shorter_limit(monkeypatch):
    limits = []

    class Watchdog(threading.Timer):
        """Records how long it was set for."""

        def __init__(self, seconds, action):
            """Note the time, then work as usual."""
            limits.append(seconds)
            super().__init__(seconds, action)

    monkeypatch.setattr(threading, "Timer", Watchdog)
    for limit in (2, None):
        with pytest.raises(ReportError):
            get_bytes("http://127.0.0.1:9/", {}, limit)
    assert limits == [2, edgar.DOWNLOAD_TIMEOUT_S]


def test_a_stuck_address_lookup_never_holds_up_the_queue(monkeypatch):
    """Regression (#33): one stuck lookup kept the only reports worker busy."""
    released = threading.Event()
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: released.wait(5) and [])
    started = time.monotonic()
    with pytest.raises(ReportError, match="too slow"):
        get_bytes("https://www.sec.gov/", {}, 0.2)
    assert time.monotonic() - started < 2
    released.set()
