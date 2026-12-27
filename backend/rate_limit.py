"""Limits on AI questions, so a public site can't use up the Gemini quota.

Two layers:
- per visitor: stops one person (or script) asking non-stop
- for everyone together: the real budget guard, because a visitor's IP can
  be faked by anyone who calls the API directly instead of through Vercel

Kept in memory, like the price cache: a restart resets the counts.
"""

import os
import threading
import time
from collections import deque

MINUTE = 60
DAY = 24 * 60 * 60

DEFAULT_LIMITS = {
    "per_client_per_minute": 5,
    "per_client_per_day": 30,
    "global_per_minute": 20,
    "global_per_day": 200,
}

# Environment variable for each limit, e.g. ASK_GLOBAL_PER_DAY=100.
ENV_NAMES = {name: f"ASK_{name.upper()}" for name in DEFAULT_LIMITS}

MESSAGES = {
    "global_per_day": "Portfolens has used today's AI budget. Try again tomorrow.",
    "global_per_minute": "Portfolens is getting a lot of questions right now. Try again in a minute.",
    "per_client_per_day": "You've reached today's question limit. Come back tomorrow.",
    "per_client_per_minute": "You're asking quickly. Try again in a minute.",
}


def client_key(forwarded_for, fallback):
    """The visitor's IP: the first X-Forwarded-For entry, else the connecting address.

    Vercel sets X-Forwarded-For to the real visitor IP and overwrites any
    value the visitor sent. Someone calling the API directly can still fake
    it, which is why there's also a limit for everyone together.
    """
    first = (forwarded_for or "").split(",")[0].strip()
    return first or fallback or "unknown"


def limits_from_env(env=None):
    """Each limit from its ASK_... environment variable, if it's a positive whole number."""
    env = os.environ if env is None else env
    limits = dict(DEFAULT_LIMITS)
    for name, env_name in ENV_NAMES.items():
        try:
            value = int(str(env.get(env_name, "")).strip())
        except ValueError:
            continue
        if value > 0:
            limits[name] = value
    return limits


def _count_since(times, since):
    """How many timestamps are newer than `since` (exactly a window ago has expired)."""
    return sum(1 for t in times if t > since)


class RateLimiter:
    """Sliding-window limits per visitor and for everyone together. Thread-safe."""

    def __init__(self, limits=None, clock=time.monotonic, max_clients=10_000, messages=None):
        """`limits` and `messages` override the defaults; `clock()` returns seconds (tests pass a fake)."""
        self._limits = {**DEFAULT_LIMITS, **(limits or {})}
        self._messages = {**MESSAGES, **(messages or {})}
        self._clock = clock
        self._max_clients = max_clients
        self._everyone = deque()
        self._clients = {}
        self._lock = threading.Lock()

    def check(self, key):
        """Record a question and return None, or return why it's refused (not recorded)."""
        with self._lock:
            now = self._clock()
            self._forget_before(self._everyone, now - DAY)
            mine = self._clients.get(key, deque())
            self._forget_before(mine, now - DAY)

            counts = {
                "global_per_day": len(self._everyone),
                "global_per_minute": _count_since(self._everyone, now - MINUTE),
                "per_client_per_day": len(mine),
                "per_client_per_minute": _count_since(mine, now - MINUTE),
            }
            for name, count in counts.items():
                if count >= self._limits[name]:
                    return self._messages[name]

            self._everyone.append(now)
            mine.append(now)
            # Re-insert so dict order is "least recently seen first".
            self._clients.pop(key, None)
            self._clients[key] = mine
            while len(self._clients) > self._max_clients:
                del self._clients[next(iter(self._clients))]
            return None

    @staticmethod
    def _forget_before(times, cutoff):
        """Drop timestamps at or before `cutoff` from the front of the deque."""
        while times and times[0] <= cutoff:
            times.popleft()