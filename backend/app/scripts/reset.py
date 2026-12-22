import argparse
import asyncio

from app.db import SessionLocal
from app.scripts.seed import reset_database


async def reset(include_policies: bool = False) -> None:
    async with SessionLocal() as session:
        await reset_database(session, include_policies=include_policies)


def main() -> None:
    parser = argparse.ArgumentParser(description="Reset and reseed the fake bank database.")
    parser.add_argument(
        "--include-policies",
        action="store_true",
        help="also truncate policy_documents and policy_chunks before reseeding the bank",
    )
    args = parser.parse_args()
    asyncio.run(reset(include_policies=args.include_policies))
    print("Reset and reseeded the fake bank.")


if __name__ == "__main__":
    main()
