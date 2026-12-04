from contextlib import contextmanager

from ai_commerce_marketplace.core import tracing
from ai_commerce_marketplace.core.config import settings
from ai_commerce_marketplace.llm.errors import ProviderUnavailable
from ai_commerce_marketplace.llm.fallback import FallbackClient
from ai_commerce_marketplace.llm.types import LLMResponse, Message, Usage


def test_tracing_is_off_in_tests():
    assert settings.langfuse_enabled is False
    assert tracing.enabled() is False


def test_observation_does_nothing_when_tracing_is_off():
    with tracing.observation("anything", input="question") as obs:
        obs.update(output="answer", level="WARNING")


class _FakeLangfuse:
    def __init__(self):
        self.started = []  # the attributes each observation was started with
        self.updates = []  # the attributes each observation was updated with

    @contextmanager
    def start_as_current_observation(self, **attrs):
        self.started.append(attrs)
        yield _FakeObservation(self)


class _FakeObservation:
    def __init__(self, client):
        self._client = client

    def update(self, **attrs):
        self._client.updates.append(attrs)


def _send_turn(monkeypatch, capture: bool) -> _FakeLangfuse:
    fake = _FakeLangfuse()
    monkeypatch.setattr(settings, "langfuse_enabled", True)
    monkeypatch.setattr(settings, "langfuse_public_key", "pk-test")
    monkeypatch.setattr(settings, "langfuse_secret_key", "sk-test")
    monkeypatch.setattr(settings, "langfuse_capture_content", capture)
    monkeypatch.setattr(tracing, "_langfuse", lambda: fake)
    with tracing.observation("model_call", as_type="generation", input="customer prompt") as obs:
        obs.update(output="customer reply", model="m", metadata={"provider": "gemini"})
    return fake


def test_content_is_not_sent_unless_asked(monkeypatch):
    fake = _send_turn(monkeypatch, capture=False)

    assert "input" not in fake.started[0]
    assert fake.updates == [{"model": "m", "metadata": {"provider": "gemini"}}]


def test_content_is_sent_when_capture_is_on(monkeypatch):
    fake = _send_turn(monkeypatch, capture=True)

    assert fake.started[0]["input"] == "customer prompt"
    assert fake.updates[0]["output"] == "customer reply"


def test_tracing_needs_both_keys(monkeypatch):
    monkeypatch.setattr(settings, "langfuse_enabled", True)
    monkeypatch.setattr(settings, "langfuse_public_key", "pk-test")
    monkeypatch.setattr(settings, "langfuse_secret_key", None)
    assert tracing.enabled() is False

    monkeypatch.setattr(settings, "langfuse_secret_key", "sk-test")
    assert tracing.enabled() is True


class _Provider:
    """A fake LLM provider: answers with ``reply`` or fails with ``error``."""

    def __init__(self, name, reply=None, error=None):
        self.name = name
        self._reply = reply
        self._error = error

    def chat(self, messages, tools=(), *, temperature=0.2, max_tokens=1024):
        if self._error is not None:
            raise self._error
        return self._reply


def _answer(provider: str) -> LLMResponse:
    return LLMResponse(
        text="ok",
        tool_calls=(),
        finish_reason="stop",
        usage=Usage(input_tokens=11, output_tokens=3),
        provider=provider,
        model="model-1",
    )


def _tracing_on(monkeypatch, capture: bool) -> _FakeLangfuse:
    fake = _FakeLangfuse()
    monkeypatch.setattr(settings, "langfuse_enabled", True)
    monkeypatch.setattr(settings, "langfuse_public_key", "pk-test")
    monkeypatch.setattr(settings, "langfuse_secret_key", "sk-test")
    monkeypatch.setattr(settings, "langfuse_capture_content", capture)
    monkeypatch.setattr(tracing, "_langfuse", lambda: fake)
    return fake


def test_each_provider_attempt_is_a_generation_span(monkeypatch):
    fake = _tracing_on(monkeypatch, capture=False)
    down = _Provider("first", error=ProviderUnavailable("down", provider="first"))
    up = _Provider("second", reply=_answer("second"))

    resp = FallbackClient([down, up]).chat([Message("user", "hi")])

    assert [s["name"] for s in fake.started] == ["llm:first", "llm:second"]
    assert all(s["as_type"] == "generation" for s in fake.started)
    # The failed attempt is marked as a warning, with the reason
    assert fake.updates[0] == {"level": "WARNING", "status_message": "unavailable"}
    # The answering attempt carries the model, the token counts and the provider
    assert fake.updates[1]["model"] == "model-1"
    assert fake.updates[1]["usage_details"] == {"input": 11, "output": 3}
    assert fake.updates[1]["metadata"] == {"provider": "second"}
    # The caller still sees which provider failed first
    assert resp.failed_providers == ("first: unavailable",)


def test_prompts_are_not_sent_per_attempt_unless_asked(monkeypatch):
    fake = _tracing_on(monkeypatch, capture=False)
    FallbackClient([_Provider("only", reply=_answer("only"))]).chat([Message("user", "hi")])

    assert "input" not in fake.started[0]
    assert fake.updates[0]["usage_details"] == {"input": 11, "output": 3}


def test_prompts_are_sent_per_attempt_when_capture_is_on(monkeypatch):
    fake = _tracing_on(monkeypatch, capture=True)
    FallbackClient([_Provider("only", reply=_answer("only"))]).chat([Message("user", "hi")])

    assert fake.started[0]["input"] == [{"role": "user", "content": "hi"}]


def test_phone_numbers_and_emails_are_masked_in_nested_data():
    data = {
        "messages": [{"role": "user", "content": "رقمي 01012345678 وايميلي ali@example.com"}],
        "phone": "+201112223334",
        "order": 10001,
    }

    masked = tracing._mask(data=data)

    text = str(masked)
    assert "01012345678" not in text
    assert "+201112223334" not in text
    assert "ali@example.com" not in text
    assert "[phone]" in text and "[email]" in text
    assert masked["order"] == 10001  # order numbers and other values are kept


def test_shutdown_sends_the_queued_traces(monkeypatch):
    sent = []

    class FakeClient:
        def shutdown(self):
            sent.append("shutdown")

    monkeypatch.setattr(tracing, "_client", FakeClient())
    tracing.shutdown()
    assert sent == ["shutdown"]


def test_shutdown_does_nothing_without_a_client(monkeypatch):
    monkeypatch.setattr(tracing, "_client", None)
    tracing.shutdown()  # must not raise
