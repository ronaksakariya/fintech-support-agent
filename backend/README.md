# Backend

Use Python 3.12 and `uv`. From this directory, run `uv sync`, then `uv run alembic upgrade head` and `uv run uvicorn app.main:app --reload`.

Ingest or replace policy chunks explicitly with `uv run --env-file .env python -m app.rag.ingest`. Try a query with `uv run --env-file .env python -m app.rag.search "your question"`; add `--show-all` to display below-cutoff scores.

Run non-model tests with `uv run --env-file .env pytest -m "not model_download"`. After ingestion, run the model-backed retrieval examples with `uv run --env-file .env pytest -m model_download`.
