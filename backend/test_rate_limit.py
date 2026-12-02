import pytest

from rate_limit import DAY, MESSAGES, MINUTE, RateLimiter, client_key, limits_from_env

SMALL = {
    "per_client_per_minute": 2,
    "per_client_per_day": 3,
    "global_per_minute": 4,
    "global_per_day": 5,
}


class FakeClock:
    """A clock tests can move forward by changing `now`."""

    def __init__(self):
        """Start at an arbitrary time."""
        self.now = 1000.0

    def __call__(self):
        """Return the current fake time."""
        return self.now


def make():
    """A limiter with small limits and a fake clock."""
    clock = FakeClock()
    return RateLimiter(SMALL, clock=clock), clock


# --- client_key ---

@pytest.mark.parametrize(
    "forwarded, fallback, expected",
    [
        ("203.0.113.7", "10.0.0.1", "203.0.113.7"),
        ("203.0.113.7, 76.76.21.9", "10.0.0.1", "203.0.113.7"),
        ("  ", "10.0.0.1", "10.0.0.1"),
        (None, "10.0.0.1", "10.0.0.1"),
        (None, None, "unknown"),
    ],
)
def test_client_key(forwarded, fallback, expected):
    assert client_key(forwarded, fallback) == expected


# --- per client ---

def test_per_client_minute_limit_then_reset():
    limiter, clock = make()
    assert limiter.check("a") is None
    assert limiter.check("a") is None
    assert limiter.check("a") == MESSAGES["per_client_per_minute"]
    clock.now += MINUTE
    assert limiter.check("a") is None


def test_per_client_day_limit_then_reset():
    limiter, clock = make()
    for _ in range(3):
        assert limiter.check("a") is None
        clock.now += MINUTE
    assert limiter.check("a") == MESSAGES["per_client_per_day"]
    clock.now += DAY
    assert limiter.check("a") is None


def test_refused_questions_are_not_counted():
    limiter, clock = make()
    limiter.check("a")
    limiter.check("a")
    for _ in range(10):
        limiter.check("a")  # all refused
    clock.now += MINUTE
    assert limiter.check("a") is None  # 3rd of the day, not the 13th


def test_clients_are_counted_separately():
    limiter, _ = make()
    limiter.check("a")
    limiter.check("a")
    assert limiter.check("a") is not None
    assert limiter.check("b") is None


# --- everyone together ---

def test_global_minute_limit_across_clients():
    limiter, clock = make()
    for key in ("a", "b", "c", "d"):
        assert limiter.check(key) is None
    assert limiter.check("e") == MESSAGES["global_per_minute"]
    clock.now += MINUTE
    assert limiter.check("e") is None


def test_global_day_limit_across_clients():
    """The budget guard: faked IPs still can't exceed it."""
    limiter, clock = make()
    for key in ("a", "b", "c", "d"):
        assert limiter.check(key) is None
    clock.now += MINUTE
    assert limiter.check("e") is None
    assert limiter.check("f") == MESSAGES["global_per_day"]
    clock.now += DAY
    assert limiter.check("f") is None


# --- memory bound ---

def test_forgets_least_recent_clients_beyond_max():
    clock = FakeClock()
    limiter = RateLimiter(SMALL | {"global_per_minute": 100, "global_per_day": 100}, clock=clock, max_clients=2)
    limiter.check("a")
    limiter.check("a")
    assert limiter.check("a") is not None  # "a" is at its minute limit
    limiter.check("b")
    limiter.check("c")  # "a" is forgotten
    assert limiter.check("a") is None


# --- limits_from_env ---

def test_limits_from_env_reads_positive_numbers_only():
    limits = limits_from_env(
        {"ASK_GLOBAL_PER_DAY": "50", "ASK_PER_CLIENT_PER_MINUTE": "0", "ASK_GLOBAL_PER_MINUTE": "lots"}
    )
    assert limits["global_per_day"] == 50
    assert limits["per_client_per_minute"] == 5  # default kept
    assert limits["global_per_minute"] == 20  # default kept


def test_limits_from_env_defaults():
    assert limits_from_env({}) == {
        "per_client_per_minute": 5,
        "per_client_per_day": 30,
        "global_per_minute": 20,
        "global_per_day": 200,
    }