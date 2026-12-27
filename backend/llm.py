"""AI providers: the only module that calls an AI over the network.

Like prices.py for market data, this keeps network code out of the pure
logic modules. agent.py receives a client with a `generate(prompt, schema)`
method and never knows which provider is behind it.

Providers: OpenRouter (plain HTTPS, OpenAI-style chat completions) and
Google Gemini (google-genai SDK).
"""

import http.client
import json
import os
import re
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from urllib.parse import urlsplit

DEFAULT_TIMEOUT_MS = 21_000  # designing a screen takes free models up to about 20s
MIN_TIMEOUT_MS = 1_000
MAX_TIMEOUT_MS = 60_000


def _sdk_client(api_key, timeout_ms):
    """Create the google-genai client with a finite request timeout (milliseconds).

    Imported here so demo mode and tests don't need the SDK configured.
    """
    from google import genai
    from google.genai import types

    return genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=timeout_ms))


class GeminiClient:
    """Calls Gemini with structured output, giving up after `timeout_ms`."""

    def __init__(self, api_key, model, timeout_ms=DEFAULT_TIMEOUT_MS, client_factory=_sdk_client):
        """`client_factory(api_key, timeout_ms)` builds the SDK client; tests pass a fake."""
        self._client = client_factory(api_key, timeout_ms)
        self._model = model
        self._timeout_s = timeout_ms / 1000

    def generate(self, prompt, schema=None, max_seconds=None):
        """Return Gemini's reply text as JSON, following `schema` if there is one.

        Gives up after the client's timeout, or `max_seconds` if that's sooner.
        """
        seconds = self._timeout_s if max_seconds is None else min(self._timeout_s, max_seconds)
        config = {
            "response_mime_type": "application/json",
            # Per request, and without retries, so the worker slot is free again at our deadline.
            "http_options": {"timeout": int(seconds * 1000), "retry_options": {"attempts": 1}},
        }
        if schema is not None:
            config["response_json_schema"] = schema

        def call():
            """The SDK call, which gets the same time limit."""
            return self._client.models.generate_content(model=self._model, contents=prompt, config=config)

        response = call_with_deadline(call, seconds)
        return response.text


OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
OPENROUTER_KEYS_URL = "https://openrouter.ai/api/v1/auth/keys"
# Used with a visitor's key unless OPENROUTER_MODEL lists free models. Chosen by
# timing every free model on 26 Dec 2026; the list changes often.
FREE_MODELS = (
    "nvidia/nemotron-3.5-super-vl:free",
    "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
)
FREE_ROUTER = "openrouter/free"  # picks a free model at random
KEY_EXCHANGE_TIMEOUT_S = 10
MAX_ERROR_DETAIL = 200
MAX_REPLY_BYTES = 1_000_000  # a layout is a few KB; anything this big is wrong
_READ_CHUNK = 65_536


class LLMError(Exception):
    """An AI provider call failed. The message never contains the API key."""


def post_json(url, headers, body, timeout_s):
    """POST JSON and return the parsed reply. Raises LLMError with a safe message.

    The whole call, from connecting to the last byte, ends by `timeout_s`: a
    watchdog cuts the connection at the deadline, so no wait (headers, an error
    body, chunk sizes, the body) can run past it, even if bytes keep trickling
    in. Socket timeouts alone restart with every byte received.

    The key travels in a header, so it can't appear in the URL or in errors.
    """
    parts = urlsplit(url)
    connection_class = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
    connection = connection_class(parts.hostname, parts.port, timeout=timeout_s)
    deadline = time.monotonic() + timeout_s
    expired = threading.Event()
    # The socket, kept from right after connecting: with "Connection: close"
    # the response takes it over and connection.sock becomes None.
    opened = []

    def cut_at_deadline():
        """Watchdog: shutting the socket down makes any blocked read return at once."""
        expired.set()
        for sock in opened:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass  # already closed

    watchdog = threading.Timer(timeout_s, cut_at_deadline)
    watchdog.daemon = True
    watchdog.start()
    response = None
    try:
        connection.connect()
        opened.append(connection.sock)
        # If the deadline passed while connecting, the watchdog found no socket
        # to cut and won't fire again, so stop here instead of carrying on.
        if expired.is_set():
            raise LLMError(f"The AI service didn't answer within {timeout_s:g} seconds.")
        path = parts.path or "/"
        if parts.query:
            path += "?" + parts.query
        connection.request("POST", path, body=json.dumps(body).encode("utf-8"), headers=headers)
        response = connection.getresponse()
        status = response.status
        raw = read_until(response, deadline, timeout_s)
    except (OSError, http.client.HTTPException) as error:
        if expired.is_set():
            raise LLMError(f"The AI service didn't answer within {timeout_s:g} seconds.") from None
        raise LLMError(f"Could not reach the AI service: {error}") from None
    finally:
        watchdog.cancel()
        if response is not None:
            response.close()  # a "Connection: close" response owns the socket, not the connection
        connection.close()
    if expired.is_set():  # the cut can look like a normal end of the reply
        raise LLMError(f"The AI service didn't answer within {timeout_s:g} seconds.")
    if status >= 400:
        detail = raw[:MAX_ERROR_DETAIL].decode("utf-8", "replace")
        raise LLMError(f"HTTP {status}: {detail}")
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        raise LLMError("The AI service sent a reply that wasn't JSON.") from None


def read_until(response, deadline, timeout_s):
    """Read the whole body in pieces, stopping at `deadline` or MAX_REPLY_BYTES.

    post_json's watchdog makes a blocked read return at the deadline; this
    loop makes sure we then stop instead of starting another read.
    """
    chunks, size = [], 0
    while True:
        if response.isclosed():  # a Content-Length body has been read in full
            return b"".join(chunks)
        if time.monotonic() >= deadline:
            raise LLMError(f"The AI service didn't answer within {timeout_s:g} seconds.")
        chunk = response.read1(_READ_CHUNK)  # returns as soon as some bytes arrive
        if not chunk:
            if response.length:  # the server promised more bytes than it sent
                raise LLMError("The AI service's reply was cut short.")
            return b"".join(chunks)
        size += len(chunk)
        if size > MAX_REPLY_BYTES:
            raise LLMError("The AI service's reply was too big.")
        chunks.append(chunk)


# An opening fence of 3+ backticks with an optional language tag, the content,
# then a closing fence at least as long as the opening one.
_CODE_FENCE = re.compile(r"^(`{3,})(?!`)[ \t]*[A-Za-z0-9_-]*[ \t]*\n?(.*?)\n?[ \t]*\1`*$", re.DOTALL)


# AI calls run on a few threads so the request can stop waiting at a hard
# deadline (the frontend's proxy gives up after about 30s). A thread can't be
# stopped from outside, so post_json's watchdog also ends the work itself at
# the deadline, freeing the thread. When every thread is busy, a new call
# fails at once instead of queueing and wasting its whole deadline.
MAX_AI_CALLS = 4
_AI_CALLS = ThreadPoolExecutor(max_workers=MAX_AI_CALLS, thread_name_prefix="ai-call")
_FREE_SLOTS = threading.BoundedSemaphore(MAX_AI_CALLS)


def call_with_deadline(fn, seconds, *args):
    """fn(*args), or LLMError if it hasn't finished within `seconds` in total.

    Raises LLMError straight away when MAX_AI_CALLS calls are still running.
    """
    if not _FREE_SLOTS.acquire(blocking=False):
        raise LLMError("The AI service is busy with other questions; try again in a moment.")

    def run():
        """Do the call on a worker thread, then give its slot back.

        The slot is released when the work really ends, not when the caller
        stops waiting, so MAX_AI_CALLS bounds the calls actually running.
        """
        try:
            return fn(*args)
        finally:
            _FREE_SLOTS.release()  # when the work really ends, not when we stop waiting

    try:
        future = _AI_CALLS.submit(run)
    except BaseException:
        _FREE_SLOTS.release()
        raise
    try:
        return future.result(timeout=seconds)
    except FutureTimeout:
        raise LLMError(f"The AI service didn't answer within {seconds:g} seconds.") from None


def strip_code_fence(text):
    """Remove a ```json ... ``` wrapper (any fence of 3+ backticks) some models add around JSON."""
    text = text.strip()
    match = _CODE_FENCE.match(text)
    return match.group(2).strip() if match else text


class OpenRouterClient:
    """Calls OpenRouter: the first model, or the next one if it's busy or down."""

    def __init__(self, api_key, models, timeout_ms=DEFAULT_TIMEOUT_MS, post=post_json):
        """`post(url, headers, body, timeout_s)` returns parsed JSON; tests pass a fake."""
        self._api_key = api_key
        self._models = list(models)
        self._timeout_s = timeout_ms / 1000
        self._post = post

    def generate(self, prompt, schema=None, max_seconds=None):
        """Return the model's reply text, which should be JSON (matching `schema`, if given).

        Gives up after the client's timeout, or `max_seconds` if that's sooner.
        """
        seconds = self._timeout_s if max_seconds is None else min(self._timeout_s, max_seconds)
        body = {"messages": [{"role": "user", "content": prompt}]}
        if len(self._models) == 1:
            body["model"] = self._models[0]
        else:
            body["models"] = self._models  # tried in order
        if FREE_ROUTER not in self._models:
            # Thinking first makes free models far too slow. Not sent to the
            # router, whose random pick may be a model that can't switch it off.
            body["reasoning"] = {"enabled": False}
        if schema is not None:
            body["response_format"] = {
                "type": "json_schema",
                # strict=False: our schema has optional fields; parse_plan checks the reply anyway
                "json_schema": {"name": "plan", "strict": False, "schema": schema},
            }
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        reply = call_with_deadline(self._post, seconds, OPENROUTER_URL, headers, body, seconds)
        try:
            content = reply["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            raise LLMError("The AI service's reply had no message.") from None
        if not isinstance(content, str):
            raise LLMError("The AI service's reply had no text.")
        return strip_code_fence(content)


def exchange_code(code, verifier, post=post_json):
    """Swap the one-time code from OpenRouter's approval page for the visitor's key.

    Returns whatever OpenRouter sent as the key (the caller checks it). Raises LLMError.
    """
    body = {"code": code, "code_verifier": verifier, "code_challenge_method": "S256"}
    headers = {"Content-Type": "application/json"}
    seconds = KEY_EXCHANGE_TIMEOUT_S
    reply = call_with_deadline(post, seconds, OPENROUTER_KEYS_URL, headers, body, seconds)
    return reply.get("key") if isinstance(reply, dict) else None


def models_from_env(value):
    """OPENROUTER_MODEL as a list: one model, or several separated by commas, best first."""
    return [model.strip() for model in (value or "").split(",") if model.strip()]


def is_free(model):
    """Whether OpenRouter never charges for this model."""
    return model.endswith(":free") or model == FREE_ROUTER


def visitor_client(api_key, env=None, post=post_json):
    """A client using a visitor's own key. Always free models, so it never spends their credits."""
    env = os.environ if env is None else env
    models = models_from_env(env.get("OPENROUTER_MODEL"))
    if not models or not all(is_free(model) for model in models):
        models = FREE_MODELS
    timeout_ms = timeout_from_env(env.get("OPENROUTER_TIMEOUT_MS", DEFAULT_TIMEOUT_MS))
    return OpenRouterClient(api_key, models, timeout_ms, post)


def timeout_from_env(value):
    """A *_TIMEOUT_MS value as a whole number of ms within limits; anything else -> default."""
    try:
        timeout_ms = int(str(value).strip())
    except (TypeError, ValueError):
        return DEFAULT_TIMEOUT_MS
    return min(max(timeout_ms, MIN_TIMEOUT_MS), MAX_TIMEOUT_MS)


def make_planner_client(env=None, client_factory=_sdk_client, post=post_json):
    """The AI client to use, or None when AI answers are off.

    OpenRouter when OPENROUTER_API_KEY and OPENROUTER_MODEL are set, otherwise
    Gemini when GEMINI_API_KEY and GEMINI_MODEL are set, otherwise None.
    """
    env = os.environ if env is None else env
    api_key = env.get("OPENROUTER_API_KEY", "").strip()
    models = models_from_env(env.get("OPENROUTER_MODEL"))
    if api_key and models:
        timeout_ms = timeout_from_env(env.get("OPENROUTER_TIMEOUT_MS", DEFAULT_TIMEOUT_MS))
        return OpenRouterClient(api_key, models, timeout_ms, post)

    api_key = env.get("GEMINI_API_KEY", "").strip()
    model = env.get("GEMINI_MODEL", "").strip()
    if not (api_key and model):
        return None
    timeout_ms = timeout_from_env(env.get("GEMINI_TIMEOUT_MS", DEFAULT_TIMEOUT_MS))
    return GeminiClient(api_key, model, timeout_ms, client_factory)