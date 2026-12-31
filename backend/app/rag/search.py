import argparse
import asyncio

from app.config import settings
from app.rag.retrieve import PolicySearchResult, retrieve_policies


def _print_results(results: list[PolicySearchResult], show_all: bool) -> None:
    if not results:
        print(
            "No policy results above the configured similarity cutoff "
            f"({settings.policy_similarity_threshold:.2f})."
        )
        return

    if show_all:
        print(
            f"Top {len(results)} current-policy results, including results below "
            f"the {settings.policy_similarity_threshold:.2f} cutoff:"
        )
    for result in results:
        print(
            f"[{result.similarity:.4f}] {result.document_title} — {result.section_title} "
            f"(chunk_id={result.chunk_id})"
        )
        print(result.content)
        print()


async def _search(query: str, show_all: bool) -> None:
    results = await retrieve_policies(query, show_all=show_all)
    _print_results(results, show_all)


def main() -> None:
    parser = argparse.ArgumentParser(description="Search current Meridian policy documents.")
    parser.add_argument("query", help="Question or phrase to search for")
    parser.add_argument(
        "--show-all",
        action="store_true",
        help="print the top current-policy results and scores even below the configured cutoff",
    )
    args = parser.parse_args()
    asyncio.run(_search(args.query, args.show_all))


if __name__ == "__main__":
    main()
