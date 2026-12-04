"""Searching the index: what is found, who may see it, and what happens when something fails.

The fake embedder scores meaning by shared letters-only words, enough to steer the order of
results. These tests say nothing about the quality of the real model (scripts/retrieval_eval.py).
Set ``TEST_QDRANT_URL`` to run them against a real server.
"""

import os
import uuid

import pytest
from qdrant_client import QdrantClient

from ai_commerce_marketplace.core.config import settings
from ai_commerce_marketplace.database.models.policy import Policy
from ai_commerce_marketplace.llm.errors import RateLimitError
from ai_commerce_marketplace.rag.vector_store import VectorStore
from ai_commerce_marketplace.services import indexing, retrieval
from ai_commerce_marketplace.services import knowledge as knowledge_svc
from ai_commerce_marketplace.services.retrieval import SearchMode, fuse, search
from tests import factories as f

# Each concept is one dimension; the last one keeps a vector from being all zeros.
CONCEPTS = (
    ("شحن", "توصيل", "delivery"),
    ("رسوم",),
    ("ارجاع", "ترجع", "refund"),
    ("ضمان", "warranty"),
)
DIM = len(CONCEPTS) + 1
SHIPPING = "## 1. رسوم الشحن\nرسوم الشحن 60 جنيه للطلب.\n\n## 2. مدة التوصيل\nالتوصيل خلال يومين."
RETURNS = "## 1. مهلة الإرجاع\nتقدر ترجع المنتج خلال 14 يوم."


class ConceptEmbedder:
    model = "concepts"
    dimensions = DIM
    batch_size = 100

    def __init__(self):
        self.fail = False

    def format_passage(self, passage):
        return f"{passage.title} {passage.text}"

    def _vector(self, text):
        return [float(sum(text.count(w) for w in words)) for words in CONCEPTS] + [0.1]

    def embed_passages(self, passages):
        return [self._vector(self.format_passage(p)) for p in passages]

    def embed_query(self, question):
        if self.fail:
            raise RateLimitError("quota")
        return self._vector(question)


@pytest.fixture
def indexer(monkeypatch):
    url = os.environ.get("TEST_QDRANT_URL")
    client = QdrantClient(url=url) if url else QdrantClient(":memory:")
    name = f"test_{uuid.uuid4().hex}"
    built = indexing.Indexer(ConceptEmbedder(), VectorStore(client, name, DIM))
    monkeypatch.setattr(indexing, "get_indexer", lambda: built)
    yield built
    if client.collection_exists(name):
        client.delete_collection(name)
    client.close()


@pytest.fixture
def policies(session):
    for slug, title, body in (
        ("shipping", "سياسة الشحن", SHIPPING),
        ("returns", "سياسة الإرجاع", RETURNS),
    ):
        session.add(Policy(slug=slug, category=slug, title_ar=title, body_md=body, version="1.0"))
    session.flush()


def add_document(session, seller, text, name="doc.txt"):
    return knowledge_svc.ingest_document(session, seller.id, name, text.encode())


@pytest.fixture
def stores(session, policies, indexer):
    first, second = f.make_seller(session), f.make_seller(session)
    add_document(session, first, "# Warranty\nOur warranty on laptops is two years.", "a.txt")
    add_document(session, second, "# Warranty\nOur warranty on phones is six months.", "b.txt")
    indexer.sync(session)
    return first, second


def cited(result):
    return [(h.source, h.section_no) for h in result.hits]


@pytest.mark.parametrize("mode", list(SearchMode))
def test_the_right_section_comes_first_with_its_citation(session, stores, mode):
    result = search(session, "رسوم الشحن كام؟", mode=mode)
    assert (result.mode, result.degraded) == (mode, False)
    first = result.hits[0]
    assert (first.source, first.section_no, first.version) == ("shipping", 1, "1.0")
    assert first.section_title == "سياسة الشحن > 1. رسوم الشحن"
    assert first.content == "رسوم الشحن 60 جنيه للطلب."
    assert (first.scope, first.store_id) == ("platform", None)


def test_meaning_is_the_default(session, stores):
    result = search(session, "رسوم الشحن")
    assert (result.mode, result.degraded) == (SearchMode.SEMANTIC, False)
    assert all(h.similarity is not None for h in result.hits)


@pytest.mark.parametrize("mode", list(SearchMode))
def test_store_documents_need_their_store(session, stores, mode):
    first, second = stores
    nobody = search(session, "warranty laptops phones", mode=mode, limit=10)
    assert all(h.scope == "platform" for h in nobody.hits)
    for seller, name in ((first, "a.txt"), (second, "b.txt")):
        result = search(
            session, "warranty laptops phones", store_ids=[seller.id], mode=mode, limit=10
        )
        found = [h for h in result.hits if h.scope == "store"]
        assert [(h.store_id, h.source) for h in found] == [(seller.id, name)]
        assert found[0].chunk_id and found[0].document_id


def test_several_stores_can_be_searched_together(session, stores):
    result = search(session, "warranty", store_ids=[s.id for s in stores], limit=10)
    assert {h.store_id for h in result.hits if h.scope == "store"} == {s.id for s in stores}


def test_a_wrong_scope_in_the_index_cannot_leak_another_store(session, stores, monkeypatch):
    """Even if the vector filter were lost, the database check keeps stores apart."""
    first, second = stores
    from qdrant_client import models

    monkeypatch.setattr(retrieval, "visible_to", lambda ids: models.Filter())
    result = search(session, "warranty laptops phones", store_ids=[first.id], limit=10)
    assert {h.store_id for h in result.hits if h.scope == "store"} == {first.id}
    nobody = search(session, "warranty laptops phones", limit=10)
    assert all(h.scope == "platform" for h in nobody.hits)


def test_deleted_text_is_never_returned(session, stores):
    first, _ = stores
    document = knowledge_svc.list_documents(session, first.id)[0]
    knowledge_svc.delete_document(session, first.id, document.id)  # still in the index
    result = search(session, "warranty laptops", store_ids=[first.id], limit=10)
    assert all(h.scope == "platform" for h in result.hits)


def test_edited_text_is_quoted_from_the_database(session, stores):
    policy = session.query(Policy).filter_by(slug="returns").one()
    policy.body_md = "## 1. مهلة الإرجاع\nتقدر ترجع المنتج خلال 30 يوم."
    session.flush()  # not indexed again yet
    result = search(session, "مهلة الإرجاع")
    assert result.hits[0].content == "تقدر ترجع المنتج خلال 30 يوم."


def test_a_removed_section_does_not_take_a_place(session, stores):
    policy = session.query(Policy).filter_by(slug="shipping").one()
    policy.body_md = "## 2. مدة التوصيل\nالتوصيل خلال يومين."
    session.flush()
    result = search(session, "رسوم الشحن", limit=1)
    assert cited(result) == [("shipping", 2)]


def test_keywords_find_an_exact_word_the_meaning_side_does_not_know(session, stores, indexer):
    first, _ = stores
    add_document(session, first, "# Model\nSerial prefix ZX81 needs registration.", "zx.txt")
    indexer.sync(session)
    result = search(session, "ZX81", store_ids=[first.id], mode=SearchMode.HYBRID)
    assert result.hits[0].source == "zx.txt"
    only_words = search(session, "ZX81", store_ids=[first.id], mode=SearchMode.KEYWORD)
    assert [h.source for h in only_words.hits] == ["zx.txt"]
    assert only_words.hits[0].similarity is None


@pytest.mark.parametrize("mode", [SearchMode.SEMANTIC, SearchMode.HYBRID])
def test_without_an_embedding_keywords_answer(session, stores, indexer, mode):
    indexer.embedder.fail = True
    result = search(session, "رسوم الشحن", mode=mode)
    assert (result.mode, result.degraded) == (SearchMode.KEYWORD, True)
    assert cited(result)[0] == ("shipping", 1)


def test_without_an_index_the_policy_search_answers(session, stores, indexer):
    indexer.store.client.delete_collection(indexer.store.collection)
    result = search(session, "رسوم الشحن", store_ids=[stores[0].id])
    assert (result.mode, result.degraded) == (retrieval.FALLBACK, True)
    assert cited(result)[0] == ("shipping", 1)


def test_with_indexing_off_the_policy_search_answers(session, policies, monkeypatch):
    monkeypatch.setattr(indexing, "get_indexer", lambda: None)
    result = search(session, "رسوم الشحن")
    assert (result.mode, result.degraded) == (retrieval.FALLBACK, True)
    assert cited(result)[0] == ("shipping", 1)


def test_low_similarity_is_ignored(session, stores, monkeypatch):
    monkeypatch.setattr(settings, "rag_min_similarity", 0.5)
    result = search(session, "عاصمة فرنسا ايه", mode=SearchMode.SEMANTIC)
    assert result.hits == ()
    assert search(session, "رسوم الشحن", mode=SearchMode.SEMANTIC).hits


@pytest.mark.parametrize("question", ["", "   "])
def test_an_empty_question_finds_nothing(session, stores, question):
    assert search(session, question).hits == ()


def test_a_question_of_stopwords_does_not_fail(session, stores):
    assert search(session, "هل ما في", mode=SearchMode.KEYWORD).hits == ()
    assert search(session, "هل ما في").hits  # meaning still ranks something


@pytest.mark.parametrize(("asked", "returned"), [(0, 1), (2, 2), (999, 5)])
def test_the_limit_is_kept_in_range(session, stores, asked, returned):
    # 3 platform sections and 2 store chunks exist.
    result = search(session, "شحن", store_ids=[s.id for s in stores], limit=asked)
    assert len(result.hits) == returned


def test_fusion_rewards_agreement():
    scores = fuse([["a", "b", "c"], ["c", "a"]])
    assert sorted(scores, key=scores.get, reverse=True) == ["a", "c", "b"]
    assert fuse([]) == {}


# ---- reranking (services/rerank.py): the order may change, the set may not ----
class Reversing:
    """A reranker that puts the candidates in the opposite order, and records what it saw."""

    def __init__(self, answer=None):
        self.seen = []
        self.answer = answer

    def order(self, question, passages):
        self.seen.append(list(passages))
        if self.answer is not None:
            return self.answer
        return list(reversed(range(len(passages))))


def test_the_reranker_decides_the_order(session, stores):
    plain = search(session, "شحن", limit=3)
    result = search(session, "شحن", limit=3, reranker=Reversing())
    assert result.reranked is True
    assert cited(result) == list(reversed(cited(plain)))


def test_the_reranker_sees_more_candidates_than_the_limit(session, stores):
    reranker = Reversing()
    result = search(session, "شحن", limit=1, reranker=reranker)
    assert len(result.hits) == 1
    assert len(reranker.seen[0]) == 3  # all three platform sections, for a limit of one
    # reversed: the last candidate of the first search is now the answer
    first_search = search(session, "شحن", limit=3)
    assert cited(result) == [cited(first_search)[-1]]


def test_a_reranker_cannot_add_or_drop_a_passage(session, stores):
    without = search(session, "شحن", limit=10)
    with_it = search(session, "شحن", limit=10, reranker=Reversing())
    assert sorted(cited(with_it)) == sorted(cited(without))


def test_no_answer_keeps_the_first_order(session, stores):
    class Silent:
        def order(self, question, passages):
            return None

    result = search(session, "شحن", limit=3, reranker=Silent())
    assert result.reranked is False
    assert cited(result) == cited(search(session, "شحن", limit=3))


@pytest.mark.parametrize("bad", [[0, 0, 1], [0, 1], [0, 1, 2, 3], [-1, 0, 1]])
def test_an_answer_that_is_not_an_order_is_ignored(session, stores, bad):
    result = search(session, "شحن", limit=3, reranker=Reversing(answer=bad))
    assert result.reranked is False
    assert cited(result) == cited(search(session, "شحن", limit=3))


def test_policies_and_store_documents_are_reranked_apart(session, stores):
    """One kind cannot be moved into the other's list, so a document cannot outrank a policy."""
    first, _ = stores
    reranker = Reversing()
    result = search(session, "warranty", store_ids=[first.id], per_scope=True, reranker=reranker)
    scopes = [h.scope for h in result.hits]
    assert scopes == sorted(scopes, key=["platform", "store"].index)  # policies still first
    assert len(reranker.seen) <= 2
    assert {h.store_id for h in result.hits if h.scope == "store"} <= {first.id}


def test_the_reranker_only_sees_what_the_store_filter_allows(session, stores):
    first, second = stores
    reranker = Reversing()
    search(session, "warranty", store_ids=[first.id], reranker=reranker)
    seen = " ".join(text for passages in reranker.seen for _, text in passages)
    assert "two years" in seen and "six months" not in seen


def test_without_an_index_the_old_search_answers_and_nothing_is_reranked(session, monkeypatch):
    monkeypatch.setattr(indexing, "get_indexer", lambda: None)
    reranker = Reversing()
    result = search(session, "شحن", reranker=reranker)
    assert (result.mode, result.reranked) == (retrieval.FALLBACK, False)
    assert reranker.seen == []
