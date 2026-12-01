"""Gemini provider: the only module that calls the AI over the network.

Like prices.py for market data, this keeps network code out of the pure
logic modules. agent.py receives a client with a `generate(prompt, schema)`
method and never imports the SDK.
"""

import os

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


def timeout_from_env(value):
    """GEMINI_TIMEOUT_MS as a whole number of ms within limits; anything else -> default."""
    try:
        timeout_ms = int(str(value).strip())
    except (TypeError, ValueError):
        return DEFAULT_TIMEOUT_MS
    return min(max(timeout_ms, MIN_TIMEOUT_MS), MAX_TIMEOUT_MS)


def make_planner_client(env=None, client_factory=_sdk_client):
    """A GeminiClient when GEMINI_API_KEY and GEMINI_MODEL are both set, else None."""
    env = os.environ if env is None else env
    api_key = env.get("GEMINI_API_KEY", "").strip()
    model = env.get("GEMINI_MODEL", "").strip()
    if not (api_key and model):
        return None
    timeout_ms = timeout_from_env(env.get("GEMINI_TIMEOUT_MS", DEFAULT_TIMEOUT_MS))
    return GeminiClient(api_key, model, timeout_ms, client_factory)
