"""One HTTP connection with a hard deadline, shared by llm.py and edgar.py.

A socket timeout restarts with every byte, and doesn't cover looking up a
site's address at all. Here every step ends by the deadline: the lookup,
connecting, encryption, and whatever is sent or read afterwards.
"""

import http.client
import queue
import socket
import ssl
import threading
import time
from contextlib import contextmanager
from urllib.parse import urlsplit

# A stuck lookup can't be stopped, only left behind on its own thread. This
# keeps a broken address service from piling up threads without end.
MAX_LOOKUPS = 8
_CLOCK_SLACK_S = 0.05  # timers can fire a little before the clock says so, mostly on Windows
_LOOKUPS = threading.BoundedSemaphore(MAX_LOOKUPS)



class OutOfTime(TimeoutError):
    """The deadline passed."""


@contextmanager
def open_connection(url, limit_s, wait_s=None):
    """Connect to the site in `url`; gives (http.client connection, `expired` event).

    Everything done inside the `with` block is cut off `limit_s` seconds after
    it was entered. `wait_s` is a shorter limit for each single wait.
    Raises OutOfTime at the deadline, and OSError or HTTPException for anything
    else. `expired` is set once the time is up: check it after reading, because
    being cut off can look like a normal end of the reply.
    """
    parts = urlsplit(url)
    secure = parts.scheme == "https"
    port = parts.port or (443 if secure else 80)
    wait_s = limit_s if wait_s is None else min(wait_s, limit_s)
    deadline = time.monotonic() + limit_s
    expired = threading.Event()
    sockets = []  # every socket we've opened, for the watchdog to cut

    def cut():
        """Watchdog: shutting a socket down makes any blocked wait on it return at once."""
        expired.set()
        for sock in sockets:
            try:
                # The plain socket's shutdown: the encrypted one's also drops its
                # encryption, which would confuse a read on another thread.
                socket.socket.shutdown(sock, socket.SHUT_RDWR)
            except OSError:
                pass  # not connected yet, or already closed

    def time_left():
        """Seconds to the deadline. Raises OutOfTime once there are none."""
        left = deadline - time.monotonic()
        if left <= 0 or expired.is_set():
            raise OutOfTime("ran out of time")
        return left

    watchdog = threading.Timer(limit_s, cut)
    watchdog.daemon = True
    watchdog.start()
    try:
        sock = _connect(_look_up(parts.hostname, port, time_left), sockets, time_left, wait_s)
        if secure:
            context = ssl.create_default_context()
            context.set_alpn_protocols(["http/1.1"])  # as http.client does
            # Kept from before the handshake, so the watchdog can cut that too
            sock = context.wrap_socket(sock, server_hostname=parts.hostname, do_handshake_on_connect=False)
            sockets.append(sock)
            time_left()  # the watchdog may have fired just before it could see this socket
            sock.do_handshake()
            connection = http.client.HTTPSConnection(parts.hostname, parts.port, context=context)
        else:
            connection = http.client.HTTPConnection(parts.hostname, parts.port)
        connection.sock = sock
        connection.auto_open = 0  # http.client must never connect again by itself, without our deadline
        time_left()
        yield connection, expired
    except (OSError, http.client.HTTPException) as error:
        if expired.is_set() or time.monotonic() >= deadline - _CLOCK_SLACK_S:
            raise OutOfTime("ran out of time") from error
        raise
    finally:
        watchdog.cancel()
        for sock in sockets:
            sock.close()


def _look_up(host, port, time_left):
    """The site's addresses, as getaddrinfo gives them. Raises OSError."""
    slots = _LOOKUPS
    if not slots.acquire(blocking=False):
        raise OSError("too many address lookups are stuck")
    answers = queue.SimpleQueue()

    def run():
        """Look it up, and leave the answer or the error for the caller, who may have gone."""
        try:
            answers.put((socket.getaddrinfo(host, port, type=socket.SOCK_STREAM), None))
        except (OSError, UnicodeError) as error:  # UnicodeError: a host name that can't be one
            answers.put(([], error))
        finally:
            slots.release()

    try:
        threading.Thread(target=run, name="address-lookup", daemon=True).start()
    except RuntimeError:  # the server can't start another thread
        slots.release()
        raise OSError("could not start an address lookup") from None
    try:
        addresses, error = answers.get(timeout=time_left())
    except queue.Empty:
        raise TimeoutError("the address lookup took too long") from None
    if error is not None:
        raise OSError(f"address lookup failed: {error}")
    return addresses


def _connect(addresses, sockets, time_left, wait_s):
    """A socket connected to the first address that answers. Raises the last OSError if none do."""
    problem = OSError("the site has no address")
    for family, kind, protocol, _name, address in addresses:
        try:
            sock = socket.socket(family, kind, protocol)  # fails for a kind this machine doesn't support
            sockets.append(sock)  # open_connection closes them all
            sock.settimeout(min(time_left(), wait_s))
            sock.connect(address)
            sock.settimeout(wait_s)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)  # as http.client does
            time_left()  # the watchdog can't cut a socket that isn't connected yet
            return sock
        except OSError as error:
            problem = error
    raise problem
