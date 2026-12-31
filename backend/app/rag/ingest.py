import asyncio
from pathlib import Path
from uuid import uuid4

from sqlalchemy import delete, select

from app.config import settings
from app.db import SessionLocal
from app.models import PolicyChunk, PolicyDocument
from app.rag.chunking import PolicyChunkText, parse_front_matter, chunk_policy
from app.rag.embeddings import encode_texts, load_embedding_model

POLICY_DIRECTORY = Path(__file__).resolve().parents[2] / "policies"


async def ingest_policies() -> tuple[int, int]:
    documents: list[tuple[PolicyDocument, list[PolicyChunkText]]] = []
    tokenizer = None if settings.uses_gemini_embeddings else load_embedding_model(settings.embedding_model).tokenizer
    for path in sorted(POLICY_DIRECTORY.glob("*.md")):
        metadata, body = parse_front_matter(path.read_text(encoding="utf-8"))
        chunks = chunk_policy(metadata, body, tokenizer)
        if not chunks:
            raise ValueError(f"Policy document {path.name} has no non-empty ## sections.")
        documents.append(
            (
                PolicyDocument(
                    id=uuid4(),
                    slug=metadata.slug,
                    title=metadata.title,
                    version=metadata.version,
                    is_current=True,
                ),
                chunks,
            )
        )

    if not documents:
        raise RuntimeError(f"No policy Markdown files found in {POLICY_DIRECTORY}.")

    chunk_texts = [
        f"title: {document.title} — {chunk.section_title} | text: {chunk.content}"
        if settings.uses_gemini_embeddings else chunk.embedding_text
        for document, chunks in documents for chunk in chunks
    ]
    embeddings = await encode_texts(chunk_texts)
    embedding_iter = iter(embeddings)

    async with SessionLocal() as session:
        async with session.begin():
            for proposed_document, chunks in documents:
                document = await session.scalar(
                    select(PolicyDocument).where(
                        PolicyDocument.slug == proposed_document.slug,
                        PolicyDocument.version == proposed_document.version,
                    ).with_for_update()
                )
                if document is None:
                    document = proposed_document
                    session.add(document)
                    await session.flush()
                else:
                    document.title = proposed_document.title
                document.embedding_model = settings.embedding_model

                await session.execute(delete(PolicyChunk).where(PolicyChunk.document_id == document.id))
                session.add_all(
                    PolicyChunk(
                        id=uuid4(),
                        document_id=document.id,
                        chunk_index=index,
                        section_title=chunk.section_title,
                        content=chunk.content,
                        embedding=next(embedding_iter),
                    )
                    for index, chunk in enumerate(chunks)
                )

    return len(documents), len(embeddings)


async def main() -> None:
    document_count, chunk_count = await ingest_policies()
    print(
        f"Ingested {document_count} policy documents and {chunk_count} chunks "
        f"using {settings.embedding_model} ({settings.embedding_dim} dimensions)."
    )


if __name__ == "__main__":
    asyncio.run(main())
