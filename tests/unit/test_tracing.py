from ai_commerce_marketplace.core import tracing
from ai_commerce_marketplace.core.config import settings


def test_tracing_is_off_in_tests():
    assert settings.langfuse_enabled is False
    assert tracing.enabled() is False


def test_observation_does_nothing_when_tracing_is_off():
    with tracing.observation("anything", input="question") as obs:
        obs.update(output="answer", level="WARNING")


def test_tracing_needs_both_keys(monkeypatch):
    monkeypatch.setattr(settings, "langfuse_enabled", True)
    monkeypatch.setattr(settings, "langfuse_public_key", "pk-test")
    monkeypatch.setattr(settings, "langfuse_secret_key", None)
    assert tracing.enabled() is False

    monkeypatch.setattr(settings, "langfuse_secret_key", "sk-test")
    assert tracing.enabled() is True
