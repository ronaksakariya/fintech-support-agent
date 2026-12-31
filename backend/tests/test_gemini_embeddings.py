import json
import os
from uuid import uuid4

import httpx2
import pytest
from google import genai
from pydantic import SecretStr
from sqlalchemy import delete, insert, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.config import GEMINI_EMBEDDING_MODEL, settings
from app.models import PolicyChunk, PolicyDocument
from app.rag import embeddings, ingest, retrieve


@pytest.fixture
def gemini_transport(monkeypatch):
    monkeypatch.setattr(settings, "embedding_model", GEMINI_EMBEDDING_MODEL)
    monkeypatch.setattr(settings, "gemini_api_key", SecretStr("test-embedding-key"))
    monkeypatch.setenv("GOOGLE_GENAI_HTTP_CLIENT", "httpx2")
    client = genai.Client

    def use_transport(respond):
        def mock_client(*, http_options, **kwargs):
            http_options.async_client_args = {"transport": httpx2.MockTransport(respond)}
            return client(http_options=http_options, **kwargs)

        monkeypatch.setattr(embeddings.genai, "Client", mock_client)

    return use_transport


async def test_gemini_embedding_batches_keep_order_and_dimensions(gemini_transport):
    batch_sizes = []

    def respond(request):
        assert request.url.path.endswith("/models/gemini-embedding-2:batchEmbedContents")
        assert request.headers["x-goog-api-key"] == "test-embedding-key"
        payload = json.loads(request.content)["requests"]
        batch_sizes.append(len(payload))
        vectors = []
        for item in payload:
            assert item["outputDimensionality"] == 1024
            assert "taskType" not in item
            value = int(item["content"]["parts"][0]["text"])
            vectors.append({"values": [value, *([0] * 1023)]})
        return httpx2.Response(200, json={"embeddings": vectors})

    gemini_transport(respond)
    vectors = await embeddings.encode_texts([str(i) for i in range(1, 34)])
    assert batch_sizes == [32, 1]
    assert [vector[0] for vector in vectors] == list(range(1, 34))


@pytest.mark.parametrize(("vectors", "error"), [
    ([], "incomplete policy embedding batch"),
    ([{"values": [1.0]}], "valid 1024-dimensional policy embeddings"),
])
async def test_gemini_rejects_invalid_embeddings(gemini_transport, vectors, error):
    gemini_transport(lambda _: httpx2.Response(200, json={"embeddings": vectors}))
    with pytest.raises(ValueError, match=error):
        await embeddings.encode_texts(["text"])


async def test_policy_ingest_and_search_use_matching_vectors(monkeypatch, tmp_path, gemini_transport):
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Requires a disposable, migrated TEST_DATABASE_URL")
    engine = create_async_engine(url)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(ingest, "SessionLocal", session_factory)
    monkeypatch.setattr(retrieve, "SessionLocal", session_factory)
    monkeypatch.setattr(ingest, "POLICY_DIRECTORY", tmp_path)
    slug = f"embedding-test-{uuid4()}"
    (tmp_path / "refund.md").write_text(
        f"---\nslug: {slug}\ntitle: Test Refund Policy\nversion: 1\n---\n\n"
        "## Refund timing\n\nRefunds take five business days.\n",
        encoding="utf-8",
    )
    seen = []
    vector = [1.0, *([0.0] * 1023)]

    def respond(request):
        payload = json.loads(request.content)["requests"]
        seen.extend(item["content"]["parts"][0]["text"] for item in payload)
        return httpx2.Response(200, json={"embeddings": [{"values": vector} for _ in payload]})

    gemini_transport(respond)
    old_doc_id, old_chunk_id = uuid4(), uuid4()
    try:
        async with session_factory.begin() as session:
            await session.execute(insert(PolicyDocument).values(
                id=old_doc_id, slug=slug, version="0", title="Old policy",
            ))
            await session.execute(insert(PolicyChunk).values(
                id=old_chunk_id, document_id=old_doc_id, chunk_index=0,
                section_title="Old section", content="Old data", embedding=vector,
            ))
        assert await ingest.ingest_policies() == (1, 1)
        assert await ingest.ingest_policies() == (1, 1)
        results = await retrieve.retrieve_policies("When is my refund due?")
        assert len(results) == 1
        result = results[0]
        assert result.document_title == "Test Refund Policy"
        assert result.section_title == "Refund timing"
        assert result.chunk_id != old_chunk_id
        assert seen == [
            "title: Test Refund Policy — Refund timing | text: Refunds take five business days.",
            "title: Test Refund Policy — Refund timing | text: Refunds take five business days.",
            "task: question answering | query: When is my refund due?",
        ]
        async with session_factory() as session:
            legacy = await session.scalar(select(PolicyDocument.embedding_model).where(PolicyDocument.id == old_doc_id))
            assert legacy == "BAAI/bge-m3"
    finally:
        async with session_factory.begin() as session:
            await session.execute(delete(PolicyDocument).where(PolicyDocument.slug == slug))
        await engine.dispose()
