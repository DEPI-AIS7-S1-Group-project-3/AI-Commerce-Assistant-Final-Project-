"""Check the Gemini embedding model with real calls, in Arabic and English.

    uv run python -m scripts.embedding_check

Needs GEMINI_API_KEY. For each question it prints the passages from closest to farthest and
whether the right one came first. Four questions: a quick check, not an evaluation.
"""

import sys

from ai_commerce_marketplace.core.config import settings
from ai_commerce_marketplace.llm.errors import LLMError
from ai_commerce_marketplace.rag.embeddings import GeminiEmbedder, Passage

PASSAGES = {
    "returns": Passage("يمكنك إرجاع المنتج خلال 14 يوما من تاريخ الاستلام.", "الإرجاع"),
    "shipping": Passage("يستغرق التوصيل داخل القاهرة من يومين إلى ثلاثة أيام.", "الشحن"),
    "warranty": Passage("All laptops come with a one-year manufacturer warranty.", "Warranty"),
}
QUESTIONS = (
    ("عايز ارجع الحاجة اللي اشتريتها، معايا كام يوم؟", "returns"),
    ("الأوردر هيوصلني امتى؟", "shipping"),
    ("اللابتوب عليه ضمان قد ايه؟", "warranty"),
    ("How long do I have to send an item back?", "returns"),
)


def main() -> int:
    try:
        embedder = GeminiEmbedder(
            api_key=settings.gemini_api_key or "",
            model=settings.embedding_model,
            dimensions=settings.embedding_dimensions,
        )
        vectors = dict(zip(PASSAGES, embedder.embed_passages(list(PASSAGES.values())), strict=True))
        correct = 0
        for question, expected in QUESTIONS:
            q = embedder.embed_query(question)
            scores = sorted(
                (
                    (sum(a * b for a, b in zip(q, v, strict=True)), name)
                    for name, v in vectors.items()
                ),
                reverse=True,
            )
            ok = scores[0][1] == expected
            correct += ok
            ranked = "  ".join(f"{name}={score:.3f}" for score, name in scores)
            print(f"{'OK  ' if ok else 'MISS'} {question}\n     {ranked}")
    except LLMError as e:
        print(f"Embedding failed ({e.code}): {e}", file=sys.stderr)
        return 1
    print(
        f"{correct}/{len(QUESTIONS)} correct ({embedder.model}, {embedder.dimensions} dimensions)"
    )
    return 0 if correct == len(QUESTIONS) else 1


if __name__ == "__main__":
    # Windows consoles default to a code page that cannot print Arabic.
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    sys.exit(main())
