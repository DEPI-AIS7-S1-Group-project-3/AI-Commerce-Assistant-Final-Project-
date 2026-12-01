"""Keyword vectors."""

from ai_commerce_marketplace.rag.lexical import passage_terms, query_terms
from ai_commerce_marketplace.services.policy_search import index_terms


def weights(vector):
    return dict(zip(vector.indices, vector.values, strict=True))


def overlap(question, passage):
    q = query_terms(index_terms(question, question=True))
    return set(q.indices) & set(passage_terms(index_terms(passage)).indices)


def test_ids_are_stable_and_sorted():
    first = passage_terms(["b", "a", "a"])
    assert first == passage_terms(["a", "b", "a"])
    assert list(first.indices) == sorted(first.indices)
    assert all(0 <= i < 2**32 for i in first.indices)


def test_repetition_counts_less_each_time():
    def weight(times):
        term = query_terms(["a"]).indices[0]
        return weights(passage_terms(["a"] * times + ["b"] * (20 - times)))[term]

    assert weight(1) < weight(2) < weight(10) < 2.2
    assert weight(2) - weight(1) > weight(10) - weight(9)


def test_a_title_word_weighs_more():
    vector = weights(passage_terms(["b"], ["a"]))
    a, b = query_terms(["a"]).indices[0], query_terms(["b"]).indices[0]
    assert vector[a] > vector[b]


def test_arabic_forms_of_a_word_meet():
    assert overlap("بترجعوا الفلوس؟", "إرجاع المبلغ")
    assert overlap("الشَّحْن", "رسوم الشحن")
    assert overlap("الشحن بكام", "رسوم")  # a colloquial price question asks about fees


def test_unrelated_text_and_stopwords_do_not_match():
    assert not overlap("هل ما في", "هل ما في الطلب")
    assert not overlap("وصفة كشري", "رسوم الشحن")


def test_empty_input():
    assert passage_terms([]).indices == ()
    assert query_terms([]).indices == ()
