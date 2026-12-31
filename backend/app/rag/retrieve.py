from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select

from app.config import settings
from app.db import SessionLocal
from app.models import PolicyChunk, PolicyDocument
from app.rag.embeddings import encode_texts


@dataclass(frozen=True)
class PolicySearchResult:
    document_title: str
    section_title: str
    chunk_id: UUID
    content: str
    similarity: float


async def retrieve_policies(query: str, *, show_all: bool = False) -> list[PolicySearchResult]:
    query = query.strip()
    if not query:
        return []

    embedding_text = f"task: question answering | query: {query}" if settings.uses_gemini_embeddings else query
    query_embedding = (await encode_texts([embedding_text]))[0]
    distance = PolicyChunk.embedding.cosine_distance(query_embedding).label("cosine_distance")
    statement = (
        select(
            PolicyDocument.title,
            PolicyChunk.section_title,
            PolicyChunk.id,
            PolicyChunk.content,
            distance,
        )
        .join(PolicyDocument, PolicyChunk.document_id == PolicyDocument.id)
        .where(PolicyDocument.is_current.is_(True), PolicyDocument.embedding_model == settings.embedding_model)
        .order_by(distance.asc())
        .limit(settings.retrieval_top_k)
    )

    async with SessionLocal() as session:
        rows = (await session.execute(statement)).all()

    results = [
        PolicySearchResult(
            document_title=row.title,
            section_title=row.section_title,
            chunk_id=row.id,
            content=row.content,
            similarity=1.0 - float(row.cosine_distance),
        )
        for row in rows
    ]
    if not results:
        return []
    if not show_all and results[0].similarity < settings.policy_similarity_threshold:
        return []
    return results
