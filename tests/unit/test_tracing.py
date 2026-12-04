from contextlib import contextmanager

from ai_commerce_marketplace.core import tracing
from ai_commerce_marketplace.core.config import settings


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
