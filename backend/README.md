# Backend

Use Python 3.12 and `uv`. From this directory, run `uv sync`, then `uv run alembic upgrade head` and `uv run uvicorn app.main:app --reload`.

Ingest or replace policy chunks explicitly with `uv run --env-file .env python -m app.rag.ingest`. Try a query with `uv run --env-file .env python -m app.rag.search "your question"`; add `--show-all` to display below-cutoff scores.

Run non-model tests with `uv run --env-file .env pytest -m "not model_download"`. After ingestion, run the model-backed retrieval examples with `uv run --env-file .env pytest -m model_download`.

For the support CLI, set `GROQ_API_KEY` in `.env`, then run `uv run --env-file .env python -m app.agent.cli --user-id <demo-user-uuid>`. Reuse the printed thread ID with `--thread-id <thread-id>` to continue a checkpointed conversation. Card blocking, complaints, and ticket creation require confirmation. Type `yes` or `no`; any other text cancels the write and starts a new turn with that text. The default model is `openai/gpt-oss-120b`. Langfuse tracing is enabled when both Langfuse keys are configured; otherwise the CLI warns and continues without tracing.

Run the agent tool-schema and Postgres checkpoint tests with `uv run --env-file .env pytest tests/test_agent_read_tools.py -q`. Run safe-action guard, ticket, audit, and confirmation tests against PostgreSQL with `uv run --env-file .env pytest tests/test_agent_safe_actions.py -q`.

Set `JWT_SECRET` in `.env` to a random value of at least 32 bytes, then start the API with `uv run --env-file .env uvicorn app.main:app --reload`. The default token lifetime is 60 minutes. The API includes `GET /demo-users`, `POST /auth/demo-login`, authenticated `GET /me`, and SSE endpoints `POST /chat/stream` and `POST /chat/resume`. Chat limits default to 4,000 characters and 30 requests per user per minute and can be changed with `API_MESSAGE_MAX_CHARS` and `API_RATE_LIMIT_PER_MINUTE`.

Run API auth, ownership, rate-limit, masking, and stream/resume checks with `uv run --env-file .env pytest tests/test_api.py -q`. The tests use a fake model, including a real PostgreSQL checkpointer confirmation/resume flow.
