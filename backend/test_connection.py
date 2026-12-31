import http.client
import shutil
import socket
import ssl
import subprocess
import threading
import time

import pytest

import connection
from connection import OutOfTime, open_connection

LOCAL = "127.0.0.1"


@pytest.fixture
def server():
    """A local listener; `server(handle)` runs handle(conn) for each visitor and returns the port."""
    listeners = []

    def start(handle):
        """Listen on a free port."""
        listener = socket.create_server((LOCAL, 0))
        listeners.append(listener)

        def run():
            """Serve until the test is over."""
            while True:
                try:
                    conn, _ = listener.accept()
                except OSError:
                    return
                threading.Thread(target=handle, args=(conn,), daemon=True).start()

        threading.Thread(target=run, daemon=True).start()
        return listener.getsockname()[1]

    yield start
    for listener in listeners:
        listener.close()


def say_hello(conn):
    """Answer one request."""
    with conn:
        conn.recv(65_536)
        conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\nhello")


def stay_silent(conn):
    """Accept the connection and never say a word."""
    with conn:
        time.sleep(5)


def get(url, limit_s, wait_s=None):
    """GET `url` and return the body."""
    with open_connection(url, limit_s, wait_s) as (conn, _expired):
        conn.request("GET", "/")
        with conn.getresponse() as response:
            return response.read()


def seconds_until_error(url, limit_s, wait_s=None):
    """How long get() takes to fail."""
    started = time.monotonic()
    with pytest.raises((OSError, http.client.HTTPException)):
        get(url, limit_s, wait_s)
    return time.monotonic() - started


def test_a_normal_request(server):
    assert get(f"http://{LOCAL}:{server(say_hello)}/", 5) == b"hello"


@pytest.fixture
def certificate(tmp_path):
    """A certificate for "localhost", made for this test: (certificate file, key file)."""
    if not shutil.which("openssl"):
        pytest.skip("needs openssl")
    cert, key = tmp_path / "cert.pem", tmp_path / "key.pem"
    command = ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=localhost"]
    extra = ["-addext", "subjectAltName=DNS:localhost", "-keyout", str(key), "-out", str(cert)]
    subprocess.run(command + extra, check=True, capture_output=True)
    return cert, key


@pytest.fixture
def secure_port(server, certificate):
    """A local HTTPS server that says hello."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(*certificate)

    def handle(conn):
        """Encrypt, then answer."""
        try:
            say_hello(context.wrap_socket(conn, server_side=True))
        except OSError:
            conn.close()  # the visitor refused our certificate

    return server(handle)


def test_an_encrypted_request(secure_port, certificate, monkeypatch):
    monkeypatch.setenv("SSL_CERT_FILE", str(certificate[0]))
    assert get(f"https://localhost:{secure_port}/", 5) == b"hello"


def test_a_certificate_we_dont_trust_is_refused(secure_port):
    with pytest.raises(ssl.SSLCertVerificationError):
        get(f"https://localhost:{secure_port}/", 5)


def test_a_certificate_for_another_site_is_refused(secure_port, certificate, monkeypatch):
    monkeypatch.setenv("SSL_CERT_FILE", str(certificate[0]))
    with pytest.raises(ssl.SSLCertVerificationError):
        get(f"https://{LOCAL}:{secure_port}/", 5)


def test_a_stuck_lookup_ends_at_the_deadline(monkeypatch):
    """#33: nothing can interrupt getaddrinfo, so it's left behind."""
    released = threading.Event()
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: released.wait(5) and [])
    assert seconds_until_error("https://example.com/", 0.2) < 1
    with pytest.raises(OutOfTime):
        get("https://example.com/", 0.1)
    released.set()


def test_stuck_lookups_cant_pile_up(monkeypatch):
    released = threading.Event()
    monkeypatch.setattr(connection, "_LOOKUPS", threading.BoundedSemaphore(1))
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: released.wait(5) and [])
    seconds_until_error("https://example.com/", 0.1)
    with pytest.raises(OSError, match="lookups are stuck"):
        get("https://example.com/", 5)
    released.set()


@pytest.mark.parametrize("error", [socket.gaierror("unknown"), UnicodeError("bad name")])
def test_a_failed_lookup(monkeypatch, error):
    def fail(*args, **kwargs):
        """Fail like a name that doesn't exist."""
        raise error

    monkeypatch.setattr(socket, "getaddrinfo", fail)
    monkeypatch.setattr(connection, "_LOOKUPS", threading.BoundedSemaphore(1))
    for _ in range(2):  # the second try shows the first gave its place back
        with pytest.raises(OSError, match="address lookup failed"):
            get("https://example.com/", 5)


def test_all_addresses_share_the_deadline(monkeypatch):
    """A site can have many addresses, and each used to get the whole timeout again."""
    address = (socket.AF_INET, socket.SOCK_STREAM, 0, "", (LOCAL, 9))
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: [address] * 20)

    def slow(sock, _address):
        """Wait as long as the socket allows, like an address that never answers."""
        time.sleep(min(sock.gettimeout(), 0.2))
        raise TimeoutError("timed out")

    monkeypatch.setattr(socket.socket, "connect", slow)
    assert seconds_until_error("http://example.com/", 0.3) < 1


def test_the_next_address_is_tried(server, monkeypatch):
    port = server(say_hello)
    closed = socket.create_server((LOCAL, 0))
    dead_port = closed.getsockname()[1]
    closed.close()
    addresses = [(socket.AF_INET, socket.SOCK_STREAM, 0, "", (LOCAL, number)) for number in (dead_port, port)]
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: addresses)
    assert get("http://example.com/", 5) == b"hello"


def test_an_unsupported_kind_of_address_is_skipped(server, monkeypatch):
    """A machine without IPv6 can't even create a socket for an IPv6 address."""
    unsupported = (-5, socket.SOCK_STREAM, 0, "", ("::1", 443))
    working = (socket.AF_INET, socket.SOCK_STREAM, 0, "", (LOCAL, server(say_hello)))
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: [unsupported, working])
    assert get("http://example.com/", 5) == b"hello"


@pytest.mark.parametrize("scheme", ["http", "https"], ids=["waiting-for-a-reply", "encryption"])
def test_a_silent_site_ends_at_the_deadline(server, scheme):
    assert seconds_until_error(f"{scheme}://{LOCAL}:{server(stay_silent)}/", 0.3) < 1


def test_a_trickling_handshake_ends_at_the_deadline(server):
    """Every byte restarts the socket's own timeout, so only the watchdog can stop this."""

    def trickle(conn):
        """Start a long, valid-looking handshake record, a byte at a time."""
        with conn:
            try:
                conn.sendall(b"\x16\x03\x03\x40\x00")
                for _ in range(250):
                    conn.sendall(b"\x02")
                    time.sleep(0.02)
            except OSError:
                pass  # cut off, as it should be

    assert seconds_until_error(f"https://{LOCAL}:{server(trickle)}/", 0.3) < 1


def test_a_single_wait_can_be_shorter(server):
    url = f"http://{LOCAL}:{server(stay_silent)}/"
    assert seconds_until_error(url, 5, 0.2) < 1
    with pytest.raises(TimeoutError) as caught:
        get(url, 5, 0.1)
    assert not isinstance(caught.value, OutOfTime)  # there was plenty of time left


def test_it_never_connects_again_by_itself(server):
    """http.client opens a new connection when the old one is gone, and that one would have no deadline."""
    with open_connection(f"http://{LOCAL}:{server(say_hello)}/", 5) as (conn, _expired):
        conn.close()
        with pytest.raises(http.client.NotConnected):
            conn.request("GET", "/")


def test_sockets_are_closed_when_the_caller_fails(server):
    with pytest.raises(ValueError, match="caller"), open_connection(f"http://{LOCAL}:{server(say_hello)}/", 5) as (conn, _):
        sock = conn.sock
        raise ValueError("a bug in the caller")
    assert sock.fileno() == -1
