from urllib.parse import parse_qs, urlsplit

import pytest

from openrouter_auth import (
    Login,
    authorize_url,
    challenge_for,
    clean_key,
    frontend_url_from_env,
    login_from_cookie,
    new_login,
)


def test_challenge_matches_the_example_in_the_pkce_standard():
    """RFC 7636, appendix B."""
    assert (
        challenge_for("dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk")
        == "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"
    )


def test_every_login_is_different_and_survives_the_cookie():
    first, second = new_login(), new_login()
    assert first.state != second.state
    assert first.verifier != second.verifier
    assert 43 <= len(first.verifier) <= 128  # the lengths PKCE allows
    assert login_from_cookie(first.to_cookie(), first.state) == first


@pytest.mark.parametrize(
    "cookie, state",
    [(None, "s"), ("", ""), ("s", "s"), ("s.", "s"), (".v", ""), ("s.v", "other"), ("s.v", ""), ("s.v", "é")],
)
def test_login_from_cookie_refuses_anything_that_doesnt_match(cookie, state):
    assert login_from_cookie(cookie, state) is None


def test_authorize_url():
    url = authorize_url(Login("st", "ver"), "https://site.example")
    assert url.startswith("https://openrouter.ai/auth?")
    query = {name: values[0] for name, values in parse_qs(urlsplit(url).query).items()}
    assert query == {
        "callback_url": "https://site.example/api/openrouter/callback",
        "code_challenge": challenge_for("ver"),
        "code_challenge_method": "S256",
        "state": "st",
        "key_label": "Portfolens",
        "limit": "1",
        "expiration": "30-days",
    }


@pytest.mark.parametrize(
    "value, expected",
    [
        ("https://site.example/", "https://site.example"),
        (" http://localhost:3000 ", "http://localhost:3000"),
        ("", None),
        (None, None),
        ("site.example", None),
        ("javascript:alert(1)", None),
        ("https://[site.example", None),  # urlsplit raises for an unmatched bracket
    ],
)
def test_frontend_url_from_env(value, expected):
    assert frontend_url_from_env(value) == expected


@pytest.mark.parametrize("value", [None, "", "short", "has space", "a;b=c-12345", "x" * 257, "line\nbreak-key"])
def test_clean_key_refuses(value):
    assert clean_key(value) is None


def test_clean_key_accepts():
    assert clean_key("sk-or-v1-0a1b2c3d") == "sk-or-v1-0a1b2c3d"
