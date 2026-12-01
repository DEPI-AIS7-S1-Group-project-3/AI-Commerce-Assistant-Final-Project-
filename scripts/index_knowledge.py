"""Bring the vector index up to date with the database.

    uv run python -m scripts.index_knowledge

Indexes the current marketplace policies and every uploaded document. Only new or changed text
is embedded, so it is safe to run again at any time: after seeding, after editing a policy, or
after an upload that could not be indexed.
"""

import sys

from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse

from ai_commerce_marketplace.core.config import settings
from ai_commerce_marketplace.database.session import SessionLocal
from ai_commerce_marketplace.llm.errors import LLMError
from ai_commerce_marketplace.services.indexing import get_indexer


def main() -> int:
    indexer = get_indexer()
    if indexer is None:
        print("Indexing is off: set QDRANT_URL and GEMINI_API_KEY in .env", file=sys.stderr)
        return 1
    try:
        with SessionLocal() as session:
            report = indexer.sync(session)
        total = indexer.store.count()
    except (ResponseHandlingException, UnexpectedResponse) as e:
        print(f"Qdrant at {settings.qdrant_url} failed: {e}", file=sys.stderr)
        print("Is it running? docker compose up -d qdrant", file=sys.stderr)
        return 1
    except LLMError as e:
        print(f"Embedding failed ({e.code}): {e}", file=sys.stderr)
        print("Batches already saved are kept; run the command again later.", file=sys.stderr)
        return 1
    print(
        f"embedded={report.embedded} updated={report.updated} "
        f"unchanged={report.unchanged} deleted={report.deleted}"
    )
    print(f"{total} passages in '{indexer.store.collection}'")
    return 0


if __name__ == "__main__":
    sys.exit(main())
