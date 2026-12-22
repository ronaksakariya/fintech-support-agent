from functools import lru_cache

from sentence_transformers import SentenceTransformer


@lru_cache(maxsize=1)
def load_embedding_model(model_name: str) -> SentenceTransformer:
    """Load the configured model once per process, always on CPU."""
    return SentenceTransformer(model_name, device="cpu")


def encode_texts(texts: list[str], model_name: str, expected_dim: int) -> list[list[float]]:
    if not texts:
        return []

    model = load_embedding_model(model_name)
    vectors = model.encode(
        texts,
        normalize_embeddings=True,
        convert_to_numpy=True,
        show_progress_bar=False,
    )
    actual_dim = int(vectors.shape[1]) if len(vectors.shape) == 2 else 0
    if actual_dim != expected_dim:
        raise ValueError(
            f"Embedding model {model_name!r} returned dimension {actual_dim}; "
            f"EMBEDDING_DIM is configured as {expected_dim}. No policy chunks were changed."
        )
    if len(vectors.shape) != 2 or vectors.shape[0] != len(texts):
        raise ValueError(
            f"Embedding model {model_name!r} returned shape {vectors.shape} for "
            f"{len(texts)} texts. No policy chunks were changed."
        )
    return vectors.tolist()
