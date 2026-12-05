"""The question-embedding cache: the same question costs no model call twice (no network)."""

import json

import httpx
import pytest

from ai_commerce_marketplace.llm.errors import LLMError
from ai_commerce_marketplace.rag.embeddings import GeminiEmbedder

KEY = "secret-key"


def make(answer, **kwargs):
    """An embedder whose API answers with ``answer(texts)``; counts every call it gets."""
    calls: list[list[str]] = []

    def handler(request):
        texts = [r["content"]["parts"][0]["text"] for r in json.loads(request.content)["requests"]]
        calls.append(texts)
        return answer(texts)

    embedder = GeminiEmbedder(
        api_key=KEY,
        dimensions=4,
        http=httpx.Client(transport=httpx.MockTransport(handler)),
        sleep=lambda _: None,
        **kwargs,
    )
    return embedder, calls


def vector_answer(texts):
    return httpx.Response(
        200,
        json={"embeddings": [{"values": [float(len(t)), 1.0, 0.0, 0.0]} for t in texts]},
    )


def test_the_same_question_is_embedded_once():
    embedder, calls = make(vector_answer)
    first = embedder.embed_query("الشحن بكام؟")
    second = embedder.embed_query("الشحن بكام؟")
    assert len(calls) == 1
    assert first == second
    assert embedder.query_cache_hits == 1


def test_a_different_question_is_embedded_again():
    embedder, calls = make(vector_answer)
    embedder.embed_query("الشحن بكام؟")
    embedder.embed_query("الضمان كام سنة؟")
    assert len(calls) == 2


def test_the_least_recently_used_question_is_dropped():
    embedder, calls = make(vector_answer, query_cache_size=2)
    embedder.embed_query("a")
    embedder.embed_query("b")
    embedder.embed_query("a")  # a is now the most recent; b is the oldest
    embedder.embed_query("c")  # evicts b
    assert len(calls) == 3
    embedder.embed_query("a")  # still remembered: no new call
    assert len(calls) == 3
    embedder.embed_query("b")  # was evicted, so the model is asked again
    assert len(calls) == 4


def test_a_failed_question_is_not_remembered():
    state = {"fail": True}

    def answer(texts):
        if state["fail"]:
            return httpx.Response(400, json={"error": {"message": "bad"}})
        return vector_answer(texts)

    embedder, calls = make(answer)
    with pytest.raises(LLMError):
        embedder.embed_query("الشحن بكام؟")
    state["fail"] = False
    embedder.embed_query("الشحن بكام؟")
    assert len(calls) == 2  # the second try reached the model and succeeded


def test_a_caller_changing_its_vector_does_not_change_the_cache():
    embedder, _ = make(vector_answer)
    vector = embedder.embed_query("الشحن بكام؟")
    vector[0] = 999.0
    assert embedder.embed_query("الشحن بكام؟")[0] != 999.0


def test_size_zero_turns_the_cache_off():
    embedder, calls = make(vector_answer, query_cache_size=0)
    embedder.embed_query("الشحن بكام؟")
    embedder.embed_query("الشحن بكام؟")
    assert len(calls) == 2
    assert embedder.query_cache_hits == 0
