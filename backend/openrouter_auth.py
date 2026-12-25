"""Connecting a visitor's own OpenRouter account (OAuth with PKCE).

1. We send the visitor to OpenRouter with a "challenge": the hash of a secret
   "verifier" that only their browser's cookie holds.
2. They approve, and OpenRouter sends them back with a one-time code.
3. The code plus the verifier buys a key (llm.py makes that call). A stolen
   code is useless without the verifier.

Pure logic: no web framework and no network. main.py sets the cookies.
"""

import base64
import hashlib
import re
import secrets
from typing import NamedTuple
from urllib.parse import urlencode, urlsplit

AUTH_URL = "https://openrouter.ai/auth"
CALLBACK_PATH = "/api/openrouter/callback"  # as the browser sees it, through the frontend's proxy

# Limits on the key we ask for, in case it ever leaks. Portfolens only uses free
# models, so $1 is plenty. The visitor can change both on OpenRouter's page.
KEY_LIMIT_USD = 1
KEY_EXPIRY = "30-days"
KEY_MAX_AGE = 30 * 24 * 60 * 60  # the cookie lasts as long as the key
LOGIN_MAX_AGE = 10 * 60  # OpenRouter's codes last 10 minutes

_KEY_PATTERN = re.compile(r"[A-Za-z0-9_\-]{8,256}")


class Login(NamedTuple):
    """One attempt to connect. `state` proves the reply belongs to it."""

    state: str
    verifier: str

    def to_cookie(self):
        """The cookie value; neither part can contain a dot."""
        return f"{self.state}.{self.verifier}"


def new_login():
    """A Login with fresh random values."""
    return Login(secrets.token_urlsafe(32), secrets.token_urlsafe(48))


def login_from_cookie(value, state):
    """The Login saved in the cookie, or None unless it matches the returned `state`."""
    saved_state, _, verifier = (value or "").partition(".")
    if not (saved_state and verifier and state):
        return None
    if not secrets.compare_digest(saved_state.encode(), state.encode()):
        return None
    return Login(saved_state, verifier)


def challenge_for(verifier):
    """The S256 challenge: base64url of the verifier's SHA-256 hash, without padding."""
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def frontend_url_from_env(value):
    """The site's address, like "https://example.com", or None (connecting is off).

    Set explicitly, never read from the request: a faked Host header could
    otherwise send a visitor's code to another site.
    """
    try:
        parts = urlsplit((value or "").strip())
    except ValueError:  # e.g. an unmatched "[": a typo here mustn't stop the API from starting
        return None
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return None
    return f"{parts.scheme}://{parts.netloc}"


def authorize_url(login, frontend_url):
    """Where to send the visitor to approve the connection."""
    return AUTH_URL + "?" + urlencode(
        {
            "callback_url": frontend_url + CALLBACK_PATH,
            "code_challenge": challenge_for(login.verifier),
            "code_challenge_method": "S256",
            "state": login.state,
            "key_label": "Portfolens",
            "limit": KEY_LIMIT_USD,
            "expiration": KEY_EXPIRY,
        }
    )


def clean_key(value):
    """The key if it looks like one, else None. Cookies can hold anything."""
    return value if isinstance(value, str) and _KEY_PATTERN.fullmatch(value) else None
