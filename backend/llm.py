"""AI providers: the only module that calls an AI over the network.

Like prices.py for market data, this keeps network code out of the pure
logic modules. agent.py receives a client with a `generate(prompt, schema)`
method and never knows which provider is behind it.

Providers: OpenRouter (plain HTTPS, OpenAI-style chat completions) and
Google Gemini (google-genai SDK).
"""

import json
import os
import re
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout

DEFAULT_TIMEOUT_MS = 15_000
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

    def generate(self, prompt, schema):
        """Return Gemini's reply text, which the schema keeps as JSON."""
        response = self._client.models.generate_content(
            model=self._model,
            contents=prompt,
            config={
                "response_mime_type": "application/json",
                "response_json_schema": schema,
            },
        )
        return response.text


OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
MAX_ERROR_DETAIL = 200


class LLMError(Exception):
    """An AI provider call failed. The message never contains the API key."""


def post_json(url, headers, body, timeout_s):
    """POST JSON and return the parsed reply. Raises LLMError with a safe message.

    The key travels in a header, so it can't appear in the URL or in errors.
    """
    data = json.dumps(body).encode("utf-8")
    request = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout_s) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        detail = error.read(MAX_ERROR_DETAIL).decode("utf-8", "replace")
        raise LLMError(f"HTTP {error.code}: {detail}") from None
    except (urllib.error.URLError, TimeoutError) as error:
        raise LLMError(f"Could not reach the AI service: {error}") from None
    except json.JSONDecodeError:
        raise LLMError("The AI service sent a reply that wasn't JSON.") from None


# An opening fence of 3+ backticks with an optional language tag, the content,
# then a closing fence at least as long as the opening one.
_CODE_FENCE = re.compile(r"^(`{3,})(?!`)[ \t]*[A-Za-z0-9_-]*[ \t]*\n?(.*?)\n?[ \t]*\1`*$", re.DOTALL)


# urllib's timeout applies to each read, not the whole call, so a reply that
# trickles in can take far longer. AI calls run on these threads so we can stop
# waiting at a hard deadline; the frontend's proxy gives up after about 30s.
_AI_CALLS = ThreadPoolExecutor(max_workers=4, thread_name_prefix="ai-call")


def call_with_deadline(fn, seconds, *args):
    """fn(*args), or LLMError if it hasn't finished within `seconds` in total.

    A call that runs over keeps going in the background until its own socket
    timeout, but nobody waits for it.
    """
    future = _AI_CALLS.submit(fn, *args)
    try:
        return future.result(timeout=seconds)
    except FutureTimeout:
        future.cancel()
        raise LLMError(f"The AI service didn't answer within {seconds:g} seconds.") from None


def strip_code_fence(text):
    """Remove a ```json ... ``` wrapper (any fence of 3+ backticks) some models add around JSON."""
    text = text.strip()
    match = _CODE_FENCE.match(text)
    return match.group(2).strip() if match else text


class OpenRouterClient:
    """Calls a model on OpenRouter with a JSON schema response format."""

    def __init__(self, api_key, model, timeout_ms=DEFAULT_TIMEOUT_MS, post=post_json):
        """`post(url, headers, body, timeout_s)` returns parsed JSON; tests pass a fake."""
        self._api_key = api_key
        self._model = model
        self._timeout_s = timeout_ms / 1000
        self._post = post

    def generate(self, prompt, schema):
        """Return the model's reply text, which should be JSON matching `schema`."""
        body = {
            "model": self._model,
            "messages": [{"role": "user", "content": prompt}],
            "response_format": {
                "type": "json_schema",
                # strict=False: our schema has optional fields; parse_plan checks the reply anyway
                "json_schema": {"name": "plan", "strict": False, "schema": schema},
            },
            # only route to models that support response_format
            "provider": {"require_parameters": True},
        }
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        reply = call_with_deadline(self._post, self._timeout_s, OPENROUTER_URL, headers, body, self._timeout_s)
        try:
            content = reply["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            raise LLMError("The AI service's reply had no message.") from None
        if not isinstance(content, str):
            raise LLMError("The AI service's reply had no text.")
        return strip_code_fence(content)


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
    model = env.get("OPENROUTER_MODEL", "").strip()
    if api_key and model:
        timeout_ms = timeout_from_env(env.get("OPENROUTER_TIMEOUT_MS", DEFAULT_TIMEOUT_MS))
        return OpenRouterClient(api_key, model, timeout_ms, post)

    api_key = env.get("GEMINI_API_KEY", "").strip()
    model = env.get("GEMINI_MODEL", "").strip()
    if not (api_key and model):
        return None
    timeout_ms = timeout_from_env(env.get("GEMINI_TIMEOUT_MS", DEFAULT_TIMEOUT_MS))
    return GeminiClient(api_key, model, timeout_ms, client_factory)