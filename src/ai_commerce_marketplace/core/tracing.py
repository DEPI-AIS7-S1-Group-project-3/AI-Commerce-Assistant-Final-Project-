"""Langfuse tracing for the assistant.

One trace per chat turn. Inside it, a span for each model call (with its token counts) and a span
for each tool call. Langfuse measures the duration of each span itself.

Tracing is on only when LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY are set (and the tests turn it
off). When it is off, ``observation`` does nothing, so the code behaves the same either way.

Prompts, tool arguments and replies hold customer data (names, addresses, phone numbers, order
details). They are sent only when LANGFUSE_CAPTURE_CONTENT=true. Otherwise only names, timings,
token counts, models and error flags leave the server.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, Literal

from langfuse import Langfuse

from ai_commerce_marketplace.core.config import settings


class _Disabled:
    """Stands in for a Langfuse observation when tracing is off."""

    def update(self, **_: Any) -> None:
        return None


class _Guarded:
    """Wraps a live observation: without LANGFUSE_CAPTURE_CONTENT it drops the input and output."""

    def __init__(self, obs: Any) -> None:
        self._obs = obs

    def update(self, **attrs: Any) -> Any:
        if not settings.langfuse_capture_content:
            attrs = {k: v for k, v in attrs.items() if k not in ("input", "output")}
        return self._obs.update(**attrs)


_client: Langfuse | None = None


def enabled() -> bool:
    return bool(
        settings.langfuse_enabled and settings.langfuse_public_key and settings.langfuse_secret_key
    )


def _langfuse() -> Langfuse:
    global _client
    if _client is None:
        _client = Langfuse(
            public_key=settings.langfuse_public_key,
            secret_key=settings.langfuse_secret_key,
            host=settings.langfuse_host,
        )
    return _client


@contextmanager
def observation(
    name: str,
    as_type: Literal["span", "generation", "tool"] = "span",
    **attrs: Any,
) -> Iterator[Any]:
    """A Langfuse observation around a block of code. Does nothing when tracing is off."""
    if not enabled():
        yield _Disabled()
        return
    if not settings.langfuse_capture_content:
        attrs.pop("input", None)
    with _langfuse().start_as_current_observation(name=name, as_type=as_type, **attrs) as obs:
        yield _Guarded(obs)
