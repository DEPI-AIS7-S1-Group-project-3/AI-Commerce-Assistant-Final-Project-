"""Try a search from the command line.

    uv run python -m scripts.search_knowledge "الشحن بكام؟"
    uv run python -m scripts.search_knowledge "warranty" --store 1 --mode semantic

Without --store only the marketplace policies are searched.
"""

import argparse
import sys

from ai_commerce_marketplace.database.session import SessionLocal
from ai_commerce_marketplace.services import retrieval

PREVIEW_CHARS = 160


def main() -> int:
    parser = argparse.ArgumentParser(description="Search the policies and store documents")
    parser.add_argument("question")
    parser.add_argument("--store", type=int, action="append", default=[], help="seller id")
    parser.add_argument(
        "--mode",
        type=retrieval.SearchMode,
        choices=list(retrieval.SearchMode),
        default=retrieval.SearchMode.SEMANTIC,
    )
    parser.add_argument("--limit", type=int, default=3)
    args = parser.parse_args()

    with SessionLocal() as session:
        result = retrieval.search(
            session, args.question, store_ids=args.store, limit=args.limit, mode=args.mode
        )
    print(f"mode={result.mode}" + (" (degraded)" if result.degraded else ""))
    if not result.hits:
        print("nothing found")
    for n, hit in enumerate(result.hits, start=1):
        origin = hit.store_name if hit.store_id else "platform"
        similarity = "" if hit.similarity is None else f" similarity={hit.similarity}"
        print(f"\n{n}. [{origin}] {hit.source} #{hit.section_no}{similarity}")
        print(f"   {hit.section_title}")
        print(f"   {' '.join(hit.content.split())[:PREVIEW_CHARS]}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    sys.exit(main())
