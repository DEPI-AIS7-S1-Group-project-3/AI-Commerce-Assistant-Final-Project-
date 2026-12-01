"""The Gemini embedding client, without the network."""

import json
import math

import httpx
import pytest

from ai_commerce_marketplace.llm.errors import (
    AuthenticationError,
    BadResponseError,
    InvalidRequestError,
    NotConfiguredError,
    ProviderUnavailable,
    RateLimitError,
)
from ai_commerce_marketplace.rag.embeddings import GeminiEmbedder, Passage

KEY = "secret-key"


def ok(request, size=128):
    texts = [r["content"]["parts"][0]["text"] for r in json.loads(request.content)["requests"]]
    return httpx.Response(
        200, json={"embeddings": [{"values": [float(len(t))] + [1.0] * (size - 1)} for t in texts]}
    )


def make(handler, **kwargs):
    waits = []
    kwargs.setdefault("dimensions", 128)
    embedder = GeminiEmbedder(
        api_key=KEY,
        http=httpx.Client(transport=httpx.MockTransport(handler)),
        sleep=waits.append,
        **kwargs,
    )
    return embedder, waits


def test_request_shape_and_key_in_header():
    seen = []

    def handler(request):
        seen.append(request)
        return ok(request)

    embedder, _ = make(handler)
    embedder.embed_passages([Passage("نص", "عنوان"), Passage("text")])
    request = seen[0]
    assert str(request.url).endswith("/models/gemini-embedding-2:batchEmbedContents")
    assert KEY not in str(request.url)
    assert request.headers["x-goog-api-key"] == KEY
    items = json.loads(request.content)["requests"]
    assert [i["content"]["parts"] for i in items] == [
        [{"text": "title: عنوان | text: نص"}],
        [{"text": "title: none | text: text"}],
    ]
    assert {(i["model"], i["outputDimensionality"]) for i in items} == {
        ("models/gemini-embedding-2", 128)
    }


def test_a_question_is_formatted_differently_from_a_passage():
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return ok(request)

    embedder, _ = make(handler)
    vector = embedder.embed_query("فين الأوردر؟")
    text = seen[0]["requests"][0]["content"]["parts"][0]["text"]
    assert text == "task: search result | query: فين الأوردر؟"
    assert len(vector) == 128


def test_large_inputs_are_split_and_keep_their_order():
    sizes = []

    def handler(request):
        sizes.append(len(json.loads(request.content)["requests"]))
        return ok(request)

    embedder, _ = make(handler)
    passages = [Passage("x" * (i + 1)) for i in range(230)]
    vectors = embedder.embed_passages(passages)
    assert sizes == [100, 100, 30]
    # The first value grows with the text length, so order is visible after normalizing.
    assert [v[0] for v in vectors] == sorted(v[0] for v in vectors)
    assert all(math.isclose(sum(x * x for x in v), 1.0) for v in vectors)


def test_batch_size_never_exceeds_the_api_limit():
    assert make(ok, batch_size=500)[0].batch_size == 100


def test_nothing_to_embed_makes_no_call():
    def handler(request):
        raise AssertionError("no call expected")

    assert make(handler)[0].embed_passages([]) == []


@pytest.mark.parametrize("status", [429, 500, 503])
def test_temporary_errors_are_retried(status):
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(status) if len(calls) < 3 else ok(request)

    embedder, waits = make(handler)
    assert len(embedder.embed_passages([Passage("p")])) == 1
    assert waits == [5.0, 10.0]


def test_gives_up_after_the_last_retry():
    embedder, waits = make(lambda r: httpx.Response(429))
    with pytest.raises(RateLimitError):
        embedder.embed_passages([Passage("p")])
    assert waits == [5.0, 10.0, 20.0, 40.0]


def test_a_question_gives_up_quickly():
    embedder, waits = make(lambda r: httpx.Response(429))
    with pytest.raises(RateLimitError):
        embedder.embed_query("q")
    assert waits == [1.0]


def test_network_errors_are_retried():
    def handler(request):
        raise httpx.ConnectTimeout("slow", request=request)

    embedder, waits = make(handler, retry_delays=(1.0,))
    with pytest.raises(ProviderUnavailable):
        embedder.embed_passages([Passage("p")])
    assert waits == [1.0]


@pytest.mark.parametrize(
    ("status", "error"), [(401, AuthenticationError), (400, InvalidRequestError)]
)
def test_permanent_errors_are_not_retried(status, error):
    embedder, waits = make(lambda r: httpx.Response(status, text="no"))
    with pytest.raises(error) as caught:
        embedder.embed_query("q")
    assert waits == []
    assert KEY not in str(caught.value)


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, text="not json"),
        httpx.Response(200, json=[]),
        httpx.Response(200, json={"embeddings": []}),
        httpx.Response(200, json={"embeddings": [{"values": [1.0] * 3072}]}),  # size ignored
        httpx.Response(200, json={"embeddings": [{"values": [0.0] * 128}]}),
        httpx.Response(200, json={"embeddings": [{}]}),
    ],
)
def test_unusable_answers_are_rejected(response):
    with pytest.raises(BadResponseError):
        make(lambda r: response)[0].embed_query("q")


def test_a_key_is_required_and_never_printed():
    with pytest.raises(NotConfiguredError):
        GeminiEmbedder(api_key="")
    assert KEY not in repr(make(ok)[0])
