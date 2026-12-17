import io
import json
import urllib.error

import pytest

import llm
from agent import FALLBACK_PLAN, plan_answer
from llm import (
    DEFAULT_TIMEOUT_MS,
    OPENROUTER_URL,
    GeminiClient,
    LLMError,
    OpenRouterClient,
    make_planner_client,
    post_json,
    strip_code_fence,
    timeout_from_env,
)


class FakeModels:
    """Stands in for sdk_client.models: records the call, then returns or raises."""

    def __init__(self, text=None, error=None):
        """`text` is the reply; `error` is raised instead if given."""
        self.text = text
        self.error = error
        self.calls = []

    def generate_content(self, **kwargs):
        """Record the arguments, then return an object with .text or raise."""
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return type("Response", (), {"text": self.text})()


class FakeFactory:
    """A client_factory that records how the SDK client was built."""

    def __init__(self, models):
        """`models` is the FakeModels the built client exposes."""
        self.models = models
        self.built_with = None

    def __call__(self, api_key, timeout_ms):
        """Record the arguments and return a client with .models."""
        self.built_with = (api_key, timeout_ms)
        return type("Client", (), {"models": self.models})()


def make(env, models=None):
    """make_planner_client with a fake SDK, returning (client, factory)."""
    factory = FakeFactory(models or FakeModels(text="{}"))
    return make_planner_client(env, client_factory=factory), factory


ENV = {"GEMINI_API_KEY": "secret", "GEMINI_MODEL": "gemini-test"}


@pytest.mark.parametrize(
    "env", [{}, {"GEMINI_API_KEY": "k"}, {"GEMINI_MODEL": "m"}, {"GEMINI_API_KEY": " ", "GEMINI_MODEL": "m"}]
)
def test_planner_off_without_key_and_model(env):
    client, factory = make(env)
    assert client is None
    assert factory.built_with is None


def test_planner_uses_a_finite_default_timeout():
    client, factory = make(ENV)
    assert isinstance(client, GeminiClient)
    assert factory.built_with == ("secret", DEFAULT_TIMEOUT_MS)


@pytest.mark.parametrize(
    "value, expected",
    [("20000", 20_000), (" 5000 ", 5_000), ("10", 1_000), ("999999", 60_000), ("soon", DEFAULT_TIMEOUT_MS), (None, DEFAULT_TIMEOUT_MS)],
)
def test_timeout_from_env(value, expected):
    assert timeout_from_env(value) == expected


def test_planner_reads_timeout_from_env():
    _, factory = make({**ENV, "GEMINI_TIMEOUT_MS": "8000"})
    assert factory.built_with == ("secret", 8_000)


def test_generate_sends_model_schema_and_json_mode():
    models = FakeModels(text='{"ok": true}')
    client, _ = make(ENV, models)
    assert client.generate("prompt", {"type": "object"}) == '{"ok": true}'
    call = models.calls[0]
    assert call["model"] == "gemini-test"
    assert call["contents"] == "prompt"
    assert call["config"] == {
        "response_mime_type": "application/json",
        "response_json_schema": {"type": "object"},
    }


def test_timeout_falls_back_to_the_dashboard():
    """A Gemini timeout must end the request with the full dashboard, not hang or crash."""
    client, _ = make(ENV, FakeModels(error=TimeoutError("deadline exceeded")))
    plan, reason = plan_answer("What moved?", [], client)
    assert plan == FALLBACK_PLAN
    assert "couldn't answer" in reason


# --- OpenRouter ---

class FakePost:
    """Stands in for post_json: records the call, then returns or raises."""

    def __init__(self, reply=None, error=None):
        """`reply` is the parsed JSON to return; `error` is raised instead if given."""
        self.reply = reply
        self.error = error
        self.calls = []

    def __call__(self, url, headers, body, timeout_s):
        """Record the arguments, then return the reply or raise."""
        self.calls.append({"url": url, "headers": headers, "body": body, "timeout_s": timeout_s})
        if self.error:
            raise self.error
        return self.reply


def chat_reply(content):
    """An OpenAI-style chat completion reply with one message."""
    return {"choices": [{"message": {"role": "assistant", "content": content}}]}


OR_ENV = {"OPENROUTER_API_KEY": "or-secret", "OPENROUTER_MODEL": "openrouter/free"}


def make_or(env, post=None):
    """make_planner_client with a fake HTTP post, returning (client, post)."""
    post = post or FakePost(reply=chat_reply("{}"))
    return make_planner_client(env, client_factory=FakeFactory(FakeModels(text="{}")), post=post), post


@pytest.mark.parametrize(
    "env", [{"OPENROUTER_API_KEY": "k"}, {"OPENROUTER_MODEL": "m"}, {"OPENROUTER_API_KEY": " ", "OPENROUTER_MODEL": "m"}]
)
def test_openrouter_needs_key_and_model(env):
    client, _ = make_or(env)
    assert client is None


def test_openrouter_chosen_when_configured():
    client, _ = make_or(OR_ENV)
    assert isinstance(client, OpenRouterClient)


def test_openrouter_wins_when_both_providers_are_configured():
    client, _ = make_or({**ENV, **OR_ENV})
    assert isinstance(client, OpenRouterClient)


def test_gemini_still_used_without_openrouter():
    client, _ = make_or(ENV)
    assert isinstance(client, GeminiClient)


def test_openrouter_sends_model_prompt_schema_and_key_in_header():
    post = FakePost(reply=chat_reply('{"ok": true}'))
    client, _ = make_or(OR_ENV, post)
    assert client.generate("prompt", {"type": "object"}) == '{"ok": true}'
    call = post.calls[0]
    assert call["url"] == OPENROUTER_URL
    assert call["headers"]["Authorization"] == "Bearer or-secret"
    assert "or-secret" not in call["url"]
    assert call["timeout_s"] == DEFAULT_TIMEOUT_MS / 1000
    body = call["body"]
    assert body["model"] == "openrouter/free"
    assert body["messages"] == [{"role": "user", "content": "prompt"}]
    assert body["response_format"]["type"] == "json_schema"
    assert body["response_format"]["json_schema"]["schema"] == {"type": "object"}
    assert body["provider"] == {"require_parameters": True}


def test_openrouter_reads_its_own_timeout():
    post = FakePost(reply=chat_reply("{}"))
    client, _ = make_or({**OR_ENV, "OPENROUTER_TIMEOUT_MS": "30000"}, post)
    client.generate("p", {})
    assert post.calls[0]["timeout_s"] == 30


@pytest.mark.parametrize(
    "reply", [{}, {"choices": []}, {"choices": [{"message": {}}]}, {"choices": [{"message": {"content": None}}]}, None]
)
def test_openrouter_reply_without_text_raises(reply):
    client, _ = make_or(OR_ENV, FakePost(reply=reply))
    with pytest.raises(LLMError):
        client.generate("p", {})


@pytest.mark.parametrize(
    "text, expected",
    [
        ('{"a": 1}', '{"a": 1}'),
        ('```json\n{"a": 1}\n```', '{"a": 1}'),
        ('```\n{"a": 1}\n```', '{"a": 1}'),
        ('  {"a": 1}  ', '{"a": 1}'),
        ('````json\n{"a": 1}\n````', '{"a": 1}'),
        ('```JSON\n{"a": 1}\n`````', '{"a": 1}'),
        ('```{"a": 1}```', '{"a": 1}'),
        ('````\n{"a": 1}\n```', '````\n{"a": 1}\n```'),
    ],
)
def test_strip_code_fence(text, expected):
    assert strip_code_fence(text) == expected


def test_four_backtick_fence_still_parses():
    """Regression: a 4-backtick fence used to leave a stray backtick at each end."""
    assert json.loads(strip_code_fence('````json\n{"ok": true}\n````')) == {"ok": True}


def test_openrouter_fenced_reply_still_parses():
    client, _ = make_or(OR_ENV, FakePost(reply=chat_reply('```json\n{"ok": true}\n```')))
    assert json.loads(client.generate("p", {})) == {"ok": True}


def test_openrouter_rate_limit_falls_back_to_the_dashboard(caplog):
    """A 429 from OpenRouter's free tier must show the full dashboard and be logged."""
    client, _ = make_or(OR_ENV, FakePost(error=LLMError("HTTP 429: Rate limit exceeded")))
    plan, reason = plan_answer("What moved?", [], client)
    assert plan == FALLBACK_PLAN
    assert "couldn't answer" in reason
    assert "429" in caplog.text


def test_post_json_http_error_is_safe(monkeypatch):
    """HTTP errors become LLMError with the status and OpenRouter's message, never the key."""
    def fake_urlopen(request, timeout):
        body = io.BytesIO(b'{"error": {"message": "Rate limit exceeded"}}')
        raise urllib.error.HTTPError(request.full_url, 429, "Too Many Requests", {}, body)

    monkeypatch.setattr(llm.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(LLMError) as caught:
        post_json(OPENROUTER_URL, {"Authorization": "Bearer or-secret"}, {}, 5)
    assert "429" in str(caught.value)
    assert "Rate limit exceeded" in str(caught.value)
    assert "or-secret" not in str(caught.value)


def test_post_json_network_error(monkeypatch):
    def fake_urlopen(request, timeout):
        raise urllib.error.URLError("no route")

    monkeypatch.setattr(llm.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(LLMError):
        post_json(OPENROUTER_URL, {}, {}, 5)


def test_post_json_sends_a_post_with_json(monkeypatch):
    seen = {}

    def fake_urlopen(request, timeout):
        seen["method"] = request.get_method()
        seen["data"] = json.loads(request.data)
        seen["timeout"] = timeout
        return io.BytesIO(b'{"ok": true}')

    monkeypatch.setattr(llm.urllib.request, "urlopen", fake_urlopen)
    assert post_json(OPENROUTER_URL, {}, {"a": 1}, 7) == {"ok": True}
    assert seen == {"method": "POST", "data": {"a": 1}, "timeout": 7}


# --- hard deadline (the frontend proxy gave up first) ---

def test_slow_reply_stops_at_the_deadline():
    """Regression: urllib's timeout is per read, so a trickling reply ran past 30s and the proxy hung up."""
    import time

    def slow_post(url, headers, body, timeout_s):
        time.sleep(1)
        return chat_reply("{}")

    client = OpenRouterClient("k", "m", timeout_ms=100, post=slow_post)
    started = time.monotonic()
    with pytest.raises(LLMError, match="didn't answer within 0.1 seconds"):
        client.generate("p", {})
    assert time.monotonic() - started < 0.5


def test_call_with_deadline_passes_results_and_errors_through():
    from llm import call_with_deadline

    assert call_with_deadline(lambda a, b: a + b, 1, 2, 3) == 5

    def broken():
        raise LLMError("HTTP 429: Rate limit exceeded")

    with pytest.raises(LLMError, match="429"):
        call_with_deadline(broken, 1)