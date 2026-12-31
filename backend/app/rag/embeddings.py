from __future__ import annotations

import math
from functools import lru_cache
from itertools import batched
from typing import TYPE_CHECKING

from google import genai
from google.genai import types

from app.config import settings

if TYPE_CHECKING:
    from sentence_transformers import SentenceTransformer


@lru_cache(maxsize=1)
def load_embedding_model(model_name: str) -> SentenceTransformer:
    # Only the optional local embedding group includes PyTorch.
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(model_name, device="cpu")


async def _encode_gemini(texts: list[str]) -> list[list[float]]:
    key = settings.gemini_api_key
    if not key or not key.get_secret_value().strip():
        raise RuntimeError("Set GEMINI_API_KEY to use Gemini policy embeddings.")

    options = types.HttpOptions(timeout=15_000, retry_options=types.HttpRetryOptions(
        attempts=2, initial_delay=0.5, max_delay=2, http_status_codes=[502, 503, 504],
    ))
    vectors = []
    async with genai.Client(api_key=key.get_secret_value(), vertexai=False, http_options=options).aio as client:
        for batch in batched(texts, 32):
            response = await client.models.embed_content(
                model=settings.embedding_model,
                contents=[types.Content(parts=[types.Part.from_text(text=text)]) for text in batch],
                config=types.EmbedContentConfig(output_dimensionality=settings.embedding_dim),
            )
            embeddings = response.embeddings or []
            if len(embeddings) != len(batch):
                raise ValueError("Gemini returned an incomplete policy embedding batch.")
            vectors.extend(embedding.values or [] for embedding in embeddings)
    return vectors


async def encode_texts(texts: list[str]) -> list[list[float]]:
    if not texts:
        return []

    if settings.uses_gemini_embeddings:
        vectors = await _encode_gemini(texts)
    else:
        model = load_embedding_model(settings.embedding_model)
        vectors = model.encode(texts, normalize_embeddings=True, convert_to_numpy=True, show_progress_bar=False).tolist()

    dimension = settings.embedding_dim
    if len(vectors) != len(texts) or any(
        len(vector) != dimension or not all(math.isfinite(value) for value in vector) or not any(vector)
        for vector in vectors
    ):
        raise ValueError(f"{settings.embedding_model} did not return valid {dimension}-dimensional policy embeddings.")
    return vectors
