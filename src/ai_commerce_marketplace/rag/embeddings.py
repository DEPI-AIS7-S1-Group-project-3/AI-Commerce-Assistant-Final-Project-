"""Turn Arabic and English text into vectors with the Gemini Embedding API.

``gemini-embedding-2`` takes no task type: what the text is for is written into the text itself,
differently for a stored passage and for a question. Both formats live here, so the two sides
of a search cannot drift apart. Vectors of different models cannot be compared, which is why
the model and the size are part of the collection name (``rag/vector_store.py``).
"""

import logging
import math
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from ai_commerce_marketplace.llm.base import raise_for_status
from ai_commerce_marketplace.llm.errors import (
    BadResponseError,
    NotConfiguredError,
    ProviderUnavailable,
    RateLimitError,
)

BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
MAX_BATCH = 100  # requests accepted by one batchEmbedContents call
RETRY_DELAYS = (5.0, 10.0, 20.0, 40.0)  # seconds; long enough for a per-minute limit to reset
QUERY_RETRY_DELAYS = (1.0,)  # a customer is waiting: fail soon and search by keywords instead
QUERY_TIMEOUT_S = 10.0
QUERY_CACHE_SIZE = 512  # questions remembered; the same question costs no model call again
PROVIDER = "gemini-embeddings"

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Passage:
    """A stored text, with the heading it sits under."""

    text: str
    title: str | None = None


class Embedder(Protocol):
    model: str
    dimensions: int
    batch_size: int

    def format_passage(self, passage: Passage) -> str:
        """Exactly what is sent to the model: a change here means the passage must be redone."""
        ...

    def embed_passages(self, passages: Sequence[Passage]) -> list[list[float]]: ...

    def embed_query(self, question: str) -> list[float]: ...


def _unit(values: Sequence[float]) -> list[float]:
    length = math.sqrt(sum(v * v for v in values))
    if not length or not math.isfinite(length):
        raise BadResponseError("the embedding is empty or invalid", provider=PROVIDER)
    return [v / length for v in values]


class GeminiEmbedder:
    def __init__(
        self,
        *,
        api_key: str,
        model: str = "gemini-embedding-2",
        dimensions: int = 768,
        batch_size: int = MAX_BATCH,
        base_url: str = BASE_URL,
        timeout: float = 30.0,
        http: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
        retry_delays: Sequence[float] = RETRY_DELAYS,
        query_retry_delays: Sequence[float] = QUERY_RETRY_DELAYS,
        query_cache_size: int = QUERY_CACHE_SIZE,
    ):
        if not api_key:
            raise NotConfiguredError("GEMINI_API_KEY is not set", provider=PROVIDER)
        self.api_key = api_key
        self.model = model
        self.dimensions = dimensions
        self.batch_size = min(batch_size, MAX_BATCH)
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._http = http or httpx.Client()
        self._sleep = sleep
        self._retry_delays = tuple(retry_delays)
        self._query_retry_delays = tuple(query_retry_delays)
        self._query_cache_size = max(0, query_cache_size)
        self._query_cache: OrderedDict[str, list[float]] = OrderedDict()
        self._query_lock = threading.Lock()
        self.query_cache_hits = 0

    def __repr__(self) -> str:  # never print the key
        return f"GeminiEmbedder(model={self.model!r}, dimensions={self.dimensions})"

    def format_passage(self, passage: Passage) -> str:
        return f"title: {passage.title or 'none'} | text: {passage.text}"

    def format_query(self, question: str) -> str:
        return f"task: search result | query: {question}"

    def embed_passages(self, passages: Sequence[Passage]) -> list[list[float]]:
        """One vector per passage, in the same order."""
        texts = [self.format_passage(p) for p in passages]
        vectors: list[list[float]] = []
        for start in range(0, len(texts), self.batch_size):
            batch = texts[start : start + self.batch_size]
            vectors.extend(self._embed(batch, self._retry_delays, self.timeout))
        return vectors

    def embed_query(self, question: str) -> list[float]:
        """The vector of a question. The same question is answered from memory, not the model.

        Only a successful answer is remembered: a failed call raises and is tried again next time.
        Copies are returned, so a caller that changes its vector cannot change the cache.
        """
        text = self.format_query(question)
        with self._query_lock:
            cached = self._query_cache.get(text)
            if cached is not None:
                self._query_cache.move_to_end(text)
                self.query_cache_hits += 1
                return list(cached)
        timeout = min(self.timeout, QUERY_TIMEOUT_S)
        vector = self._embed([text], self._query_retry_delays, timeout)[0]
        if self._query_cache_size:
            with self._query_lock:
                self._query_cache[text] = list(vector)
                self._query_cache.move_to_end(text)
                while len(self._query_cache) > self._query_cache_size:
                    self._query_cache.popitem(last=False)
        return list(vector)

    def _embed(
        self, texts: list[str], delays: Sequence[float], timeout: float
    ) -> list[list[float]]:
        payload = {
            "requests": [
                {
                    "model": f"models/{self.model}",
                    "content": {"parts": [{"text": text}]},
                    "outputDimensionality": self.dimensions,
                }
                for text in texts
            ]
        }
        data = self._post(payload, delays, timeout)
        try:
            vectors = [item["values"] for item in data["embeddings"]]
        except (KeyError, TypeError) as e:
            raise BadResponseError("unexpected embedding response", provider=PROVIDER) from e
        if len(vectors) != len(texts):
            raise BadResponseError(
                f"asked for {len(texts)} embeddings, got {len(vectors)}", provider=PROVIDER
            )
        if any(len(v) != self.dimensions for v in vectors):
            raise BadResponseError(
                f"the embeddings do not have {self.dimensions} dimensions", provider=PROVIDER
            )
        return [_unit(v) for v in vectors]

    def _post(self, payload: dict[str, Any], delays: Sequence[float], timeout: float) -> Any:
        """POST, waiting and trying again on a rate limit or a temporary failure."""
        for delay in (*delays, None):
            try:
                return self._post_once(payload, timeout)
            except (RateLimitError, ProviderUnavailable) as e:
                if delay is None:
                    raise
                logger.warning("%s: %s, retrying in %.0fs", PROVIDER, e.code, delay)
                self._sleep(delay)
        raise AssertionError("unreachable")

    def _post_once(self, payload: dict[str, Any], timeout: float) -> Any:
        try:
            resp = self._http.post(
                f"{self.base_url}/models/{self.model}:batchEmbedContents",
                headers={"x-goog-api-key": self.api_key},  # never in the URL, so never logged
                json=payload,
                timeout=timeout,
            )
        except httpx.TransportError as e:  # includes timeouts
            raise ProviderUnavailable(
                f"{PROVIDER} network error: {type(e).__name__}", provider=PROVIDER
            ) from e
        raise_for_status(PROVIDER, resp)
        try:
            return resp.json()
        except ValueError as e:
            raise BadResponseError(f"{PROVIDER} returned invalid JSON", provider=PROVIDER) from e
