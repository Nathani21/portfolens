import json
import threading
import time

import pytest

import llm
from agent import FALLBACK_PLAN, plan_answer
from llm import (
    DEFAULT_TIMEOUT_MS,
    FREE_MODELS,
    OPENROUTER_URL,
    GeminiClient,
    LLMError,
    OpenRouterClient,
    exchange_code,
    make_planner_client,
    post_json,
    strip_code_fence,
    timeout_from_env,
    visitor_client,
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
        "http_options": {"timeout": DEFAULT_TIMEOUT_MS, "retry_options": {"attempts": 1}},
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
    assert "reasoning" not in body  # the router may pick a model that can't switch it off


def test_openrouter_tries_several_models_in_order_without_thinking():
    post = FakePost(reply=chat_reply("{}"))
    client, _ = make_or({**OR_ENV, "OPENROUTER_MODEL": " a/fast:free , b/backup:free,"}, post)
    client.generate("p")
    body = post.calls[0]["body"]
    assert body["models"] == ["a/fast:free", "b/backup:free"]
    assert "model" not in body
    assert body["reasoning"] == {"enabled": False}
    assert "response_format" not in body  # no schema given


@pytest.mark.parametrize("max_seconds, expected", [(6, 6), (999, DEFAULT_TIMEOUT_MS / 1000), (None, DEFAULT_TIMEOUT_MS / 1000)])
def test_openrouter_uses_the_shorter_time_limit(max_seconds, expected):
    post = FakePost(reply=chat_reply("{}"))
    client, _ = make_or(OR_ENV, post)
    client.generate("p", {}, max_seconds)
    assert post.calls[0]["timeout_s"] == expected


def test_gemini_frees_its_slot_at_the_shorter_time_limit(monkeypatch):
    """Regression: the SDK kept its own longer timeout, so the slot stayed taken after we gave up."""

    class PunctualModels:
        """Stands in for sdk_client.models: waits for the request's own timeout, then fails."""

        def generate_content(self, config, **kwargs):
            """Without a timeout in the request, wait like the 5-second client."""
            time.sleep(config.get("http_options", {}).get("timeout", 5000) / 1000)
            raise TimeoutError("SDK timeout")

    class Sdk:
        """An SDK client with those models."""

        models = PunctualModels()

    monkeypatch.setattr(llm, "_FREE_SLOTS", threading.BoundedSemaphore(1))
    client = GeminiClient("k", "m", timeout_ms=5000, client_factory=lambda key, timeout_ms: Sdk())
    with pytest.raises((LLMError, TimeoutError)):
        client.generate("p", max_seconds=0.1)
    time.sleep(0.3)
    assert llm._FREE_SLOTS.acquire(blocking=False)


def test_the_real_gemini_sdk_accepts_our_request_settings():
    """Checks the setting names against the installed SDK. No network."""
    types = pytest.importorskip("google.genai.types")
    models = FakeModels(text="{}")
    client, _ = make(ENV, models)
    client.generate("p", {"type": "object"}, 6)
    config = types.GenerateContentConfig(**models.calls[0]["config"])
    assert config.http_options.timeout == 6000
    assert config.http_options.retry_options.attempts == 1


def test_gemini_gives_up_at_the_shorter_time_limit():
    release = threading.Event()

    class SlowModels:
        """Stands in for sdk_client.models and never answers in time."""

        def generate_content(self, **kwargs):
            """Block until the test is over."""
            release.wait(5)

    class SlowSdk:
        """An SDK client with slow models."""

        models = SlowModels()

    client = GeminiClient("k", "m", client_factory=lambda key, timeout_ms: SlowSdk())
    try:
        with pytest.raises(LLMError, match="didn't answer within 0.1 seconds"):
            client.generate("p", max_seconds=0.1)
    finally:
        release.set()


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


# --- hard deadline (the frontend proxy gave up first) ---

def test_slow_reply_stops_at_the_deadline():
    """Regression: urllib's timeout is per read, so a trickling reply ran past 30s and the proxy hung up."""
    import time

    def slow_post(url, headers, body, timeout_s):
        """Wait past the deadline, like an AI service that never answers."""
        time.sleep(1)
        return chat_reply("{}")

    client = OpenRouterClient("k", ["m"], timeout_ms=100, post=slow_post)
    started = time.monotonic()
    with pytest.raises(LLMError, match="didn't answer within 0.1 seconds"):
        client.generate("p", {})
    assert time.monotonic() - started < 0.5


def test_call_with_deadline_passes_results_and_errors_through():
    from llm import call_with_deadline

    assert call_with_deadline(lambda a, b: a + b, 1, 2, 3) == 5

    def broken():
        """Fail, to check errors pass straight through."""
        raise LLMError("HTTP 429: Rate limit exceeded")

    with pytest.raises(LLMError, match="429"):
        call_with_deadline(broken, 1)


# --- threads are freed and the pool can't be exhausted (CodeRabbit on #32) ---

def test_busy_threads_fail_fast_then_recover():
    """Slow calls can't starve later ones: when all threads are busy, a call fails at once,
    and once the slow calls end their threads serve healthy calls again."""
    import threading
    import time

    from llm import MAX_AI_CALLS, call_with_deadline

    release = threading.Event()

    def blocked():
        """Hold a worker slot until the test releases it."""
        release.wait(5)
        return "late"

    try:
        for _ in range(MAX_AI_CALLS):
            with pytest.raises(LLMError):
                call_with_deadline(blocked, 0.05)
        started = time.monotonic()
        with pytest.raises(LLMError, match="busy"):
            call_with_deadline(lambda: "ok", 5)
        assert time.monotonic() - started < 0.1  # failed at once, didn't wait 5s
    finally:
        release.set()

    give_up = time.monotonic() + 2
    while True:
        try:
            assert call_with_deadline(lambda: "ok", 1) == "ok"
            break
        except LLMError:
            assert time.monotonic() < give_up, "threads never came back"
            time.sleep(0.01)


# --- real sockets (CodeRabbit on #32: BytesIO never touched the socket code) ---

LAST_REQUEST = {}


def read_request(conn):
    """Read the whole HTTP request and keep it in LAST_REQUEST."""
    # Closing a socket with unread data sends a reset instead of a clean close,
    # which made these tests flaky, so every handler reads the request first.
    data = b""
    while b"\r\n\r\n" not in data:
        more = conn.recv(65536)
        if not more:
            return  # the client hung up before finishing its request
        data += more
    head, _, body = data.partition(b"\r\n\r\n")
    length = 0
    for line in head.split(b"\r\n"):
        name, _, value = line.partition(b":")
        if name.strip().lower() == b"content-length":
            length = int(value)
    while len(body) < length:
        more = conn.recv(65536)
        if not more:
            return
        body += more
    LAST_REQUEST.update(line=head.split(b"\r\n")[0], head=head, body=body)


@pytest.fixture
def local_server():
    """Start a throwaway HTTP server on localhost; `handler(conn)` writes the raw reply."""
    import socket
    import threading

    servers = []

    def start(handler):
        """Listen on a free port and serve each connection with `handler`."""
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(5)
        servers.append(srv)

        def serve():
            """Accept connections until the server socket is closed."""
            while True:
                try:
                    conn, _ = srv.accept()
                except OSError:
                    return  # server closed at the end of the test

                def handle(c=conn):
                    """Read the request, write the reply, then close the connection."""
                    with c:
                        read_request(c)
                        try:
                            handler(c)
                        except OSError:
                            pass  # the client hung up, as the deadline tests expect

                threading.Thread(target=handle, daemon=True).start()

        threading.Thread(target=serve, daemon=True).start()
        return f"http://127.0.0.1:{srv.getsockname()[1]}/"

    yield start
    for srv in servers:
        srv.close()


BODY = b'{"choices": [{"message": {"content": "{}"}}]}'


def reply_with_length(conn):
    """Reply with a Content-Length body."""
    conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: %d\r\n\r\n" % len(BODY) + BODY)


def reply_chunked(conn):
    """Reply with a chunked body in two parts."""
    head = b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nTransfer-Encoding: chunked\r\n\r\n"
    half = len(BODY) // 2
    chunks = b"".join(b"%x\r\n%s\r\n" % (len(part), part) for part in (BODY[:half], BODY[half:]))
    conn.sendall(head + chunks + b"0\r\n\r\n")


def reply_until_close(conn):
    """Reply with a body that ends when the connection closes."""
    conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nConnection: close\r\n\r\n" + BODY)


@pytest.mark.parametrize("handler", [reply_with_length, reply_chunked, reply_until_close])
def test_real_replies_are_read_however_they_end(local_server, handler):
    """Regression: a Content-Length reply closed the socket after the last read, and the
    next settimeout() on it raised "Bad file descriptor", so good answers fell back."""
    assert post_json(local_server(handler), {}, {}, 2) == json.loads(BODY)


def test_real_trickling_reply_stops_at_the_deadline(local_server):
    import time

    def trickle(conn):
        """Send headers, then a space every 50 ms forever."""
        conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n\r\n")
        while True:
            conn.sendall(b" ")
            time.sleep(0.05)

    started = time.monotonic()
    with pytest.raises(LLMError, match="didn't answer within 0.3 seconds"):
        post_json(local_server(trickle), {}, {}, 0.3)
    assert time.monotonic() - started < 0.8


def test_post_json_sends_a_post_with_json(local_server):
    seen = {}

    def record(conn):
        """Remember the request, then reply with a small JSON body."""
        seen.update(LAST_REQUEST)
        reply_with_length(conn)

    url = local_server(record) + "v1/chat?x=1"
    assert post_json(url, {"Authorization": "Bearer or-secret", "Content-Type": "application/json"}, {"a": 1}, 2) == json.loads(BODY)
    assert seen["line"] == b"POST /v1/chat?x=1 HTTP/1.1"
    assert b"authorization: bearer or-secret" in seen["head"].lower()
    assert json.loads(seen["body"]) == {"a": 1}


def test_http_error_keeps_status_and_message_but_not_the_key(local_server):
    def rate_limited(conn):
        """Reply 429 with an error message."""
        body = b'{"error": {"message": "Rate limit exceeded"}}'
        conn.sendall(b"HTTP/1.1 429 Too Many Requests\r\nContent-Length: %d\r\n\r\n" % len(body) + body)

    with pytest.raises(LLMError) as caught:
        post_json(local_server(rate_limited), {"Authorization": "Bearer or-secret"}, {}, 2)
    assert "HTTP 429" in str(caught.value)
    assert "Rate limit exceeded" in str(caught.value)
    assert "or-secret" not in str(caught.value)


def test_nothing_listening_is_could_not_reach():
    import socket

    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()  # now nothing listens on that port
    with pytest.raises(LLMError, match="Could not reach the AI service"):
        # 10s: Windows retries a refused connection for about 2s before giving up
        post_json(f"http://127.0.0.1:{port}/", {}, {}, 10)


def test_reply_cut_short_is_an_llm_error(local_server):
    def cut_short(conn):
        """Promise 100 bytes, send fewer, then hang up."""
        conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\n{\"choices\"")

    with pytest.raises(LLMError):
        post_json(local_server(cut_short), {}, {}, 2)


def test_oversized_reply_is_refused(local_server, monkeypatch):
    monkeypatch.setattr(llm, "MAX_REPLY_BYTES", 100)
    big = b"[" + b"1," * 500 + b"1]"

    def huge(conn):
        """Reply with a body bigger than the patched size cap."""
        conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % len(big) + big)

    with pytest.raises(LLMError, match="too big"):
        post_json(local_server(huge), {}, {}, 2)


def trickle_forever(conn, start, unit):
    """Send `start`, then repeat `unit` every 50 ms until the client hangs up."""
    import time

    conn.sendall(start)
    while True:
        conn.sendall(unit)
        time.sleep(0.05)


@pytest.mark.parametrize(
    "start, unit",
    [
        (b"HTTP/1.1 200 OK\r\n", b"X-Wait: 1\r\n"),  # headers never finish
        (b"HTTP/1.1 500 Oops\r\n\r\n", b" "),  # an error body that never ends
        (b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n", b"0"),  # a chunk size that never ends
        # Regression (CodeRabbit on #32): with "Connection: close" the response takes the
        # socket and connection.sock becomes None, so the watchdog had nothing to cut.
        (b"HTTP/1.1 200 OK\r\nConnection: close\r\nTransfer-Encoding: chunked\r\n\r\n", b"0"),
    ],
    ids=["headers", "error-body", "chunk-size", "connection-close-chunk-size"],
)
def test_every_wait_stops_at_the_deadline(local_server, start, unit):
    """Regression (CodeRabbit on #32): headers, error bodies and chunk sizes used
    per-read timeouts that restart with every byte, so they could run forever."""
    import time

    started = time.monotonic()
    with pytest.raises(LLMError, match="didn't answer within 0.3 seconds"):
        post_json(local_server(lambda conn: trickle_forever(conn, start, unit)), {}, {}, 0.3)
    assert time.monotonic() - started < 0.8



def test_valid_json_cut_short_is_not_accepted(local_server):
    """Regression (CodeRabbit on #32): read1() returns b"" at an early EOF without
    IncompleteRead, so a truncated reply that happened to be valid JSON was accepted."""
    def truncated(conn):
        """Send valid JSON that is shorter than its Content-Length."""
        conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\n{}")

    with pytest.raises(LLMError, match="cut short"):
        post_json(local_server(truncated), {}, {}, 2)


def test_deadline_passing_while_connecting_still_stops_the_call(local_server, monkeypatch):
    """Regression (CodeRabbit on #32): the watchdog fired while there was no socket yet,
    found nothing to cut, and the call then ran on with no deadline."""
    import http.client
    import time

    real_connect = http.client.HTTPConnection.connect

    def slow_connect(self):
        """Connect only after the deadline has passed."""
        time.sleep(0.3)  # longer than the 0.1s deadline
        real_connect(self)

    monkeypatch.setattr(http.client.HTTPConnection, "connect", slow_connect)
    # Headers that trickle forever: with no cut, this call would never end.
    url = local_server(lambda conn: trickle_forever(conn, b"HTTP/1.1 200 OK\r\n", b"X-Wait: 1\r\n"))
    started = time.monotonic()
    with pytest.raises(LLMError, match="didn't answer within 0.1 seconds"):
        post_json(url, {}, {}, 0.1)
    assert time.monotonic() - started < 0.8


def test_response_is_closed_when_reading_fails(local_server, monkeypatch):
    """Guard: a "Connection: close" response owns its socket, so post_json closes it."""
    import http.client

    closed = []
    real_close = http.client.HTTPResponse.close

    def spy_close(self):
        """Record that the response was closed, then close it."""
        closed.append(True)
        real_close(self)

    monkeypatch.setattr(http.client.HTTPResponse, "close", spy_close)
    monkeypatch.setattr(llm, "MAX_REPLY_BYTES", 10)

    def big_until_close(conn):
        """Send a body past the patched size cap, ended by closing."""
        conn.sendall(b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n" + b"x" * 1000)

    with pytest.raises(LLMError, match="too big"):
        post_json(local_server(big_until_close), {}, {}, 2)
    assert closed

# --- the visitor's own OpenRouter account ---

def test_exchange_code_sends_the_verifier_and_returns_the_key():
    calls = []

    def post(url, headers, body, timeout_s):
        """Record the call and reply like OpenRouter."""
        calls.append((url, headers, body))
        return {"key": "sk-or-v1-new"}

    assert exchange_code("abc", "secret-verifier", post) == "sk-or-v1-new"
    url, headers, body = calls[0]
    assert url == "https://openrouter.ai/api/v1/auth/keys"
    assert body == {"code": "abc", "code_verifier": "secret-verifier", "code_challenge_method": "S256"}
    assert "Authorization" not in headers  # our own key must not be sent


@pytest.mark.parametrize("reply", [{}, [], None, "text"])
def test_exchange_code_without_a_key_in_the_reply(reply):
    assert exchange_code("abc", "v", lambda *args: reply) is None


def test_exchange_code_stops_waiting_at_the_deadline(monkeypatch):
    """Even a wait post_json can't cut short, like a stalled DNS lookup."""
    monkeypatch.setattr(llm, "KEY_EXCHANGE_TIMEOUT_S", 0.1)
    release = threading.Event()

    def stalled(*args):
        """Block until the test is over."""
        release.wait(5)

    started = time.monotonic()
    try:
        with pytest.raises(LLMError, match="didn't answer within 0.1 seconds"):
            exchange_code("abc", "v", stalled)
        assert time.monotonic() - started < 2
    finally:
        release.set()


@pytest.mark.parametrize(
    "ours, used",
    [
        ("some/paid-model", list(FREE_MODELS)),
        ("a/fast:free,some/paid-model", list(FREE_MODELS)),  # one paid model could cost them money
        ("", list(FREE_MODELS)),
        ("a/fast:free,b/backup:free", ["a/fast:free", "b/backup:free"]),
    ],
)
def test_visitor_client_uses_their_key_and_only_free_models(ours, used):
    calls = []

    def post(url, headers, body, timeout_s):
        """Record the call and reply with an empty object."""
        calls.append((headers, body))
        return {"choices": [{"message": {"content": "{}"}}]}

    env = {"OPENROUTER_API_KEY": "ours", "OPENROUTER_MODEL": ours}
    assert visitor_client("theirs-key", env, post).generate("p", {}) == "{}"
    headers, body = calls[0]
    assert headers["Authorization"] == "Bearer theirs-key"
    assert body["models"] == used
