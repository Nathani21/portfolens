import pytest

from agent import FALLBACK_PLAN, plan_answer
from llm import DEFAULT_TIMEOUT_MS, GeminiClient, make_planner_client, timeout_from_env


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
