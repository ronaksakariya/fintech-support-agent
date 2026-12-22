# Fintech Support Agent

Spec 1 provides the local foundation and deterministic fake bank. It contains a FastAPI health endpoint and a placeholder Next.js page; later specs add policy ingestion and customer support behavior.

## Local development

Requirements: Docker Compose, Python 3.12, `uv`, Node.js, and npm. From the repository root, create the local environment file and start only PostgreSQL:

```sh
cp .env.example .env
docker compose up -d db
```

Run the backend from a terminal:

```sh
cd backend
cp ../.env .env
uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app --reload
```

The backend reads `.env` from its working directory. In another terminal, start the placeholder frontend:

```sh
cd frontend
npm install
npm run dev
```

The API health check is at `http://localhost:8000/health`; the frontend is at `http://localhost:3000`.

## Fake bank and tests

Run these commands from `backend/` after copying the root `.env` as shown above:

```sh
uv run python -m app.scripts.seed
uv run python -m app.scripts.reset
uv run python -m app.scripts.reset --include-policies
uv run --env-file .env pytest -m "not model_download"
```

The root `.env` points `DATABASE_URL` and `TEST_DATABASE_URL` at the host-published PostgreSQL port. The normal test command includes the seed-reset-seed round-trip and skips model-backed checks.

## Policy knowledge base

Policy ingestion is explicit; starting the API does not load the model or ingest documents. From `backend/`, install the CPU-only PyTorch dependencies, then ingest the eight Markdown policies:

```sh
uv sync
uv run --env-file .env python -m app.rag.ingest
```

The model uses the default Hugging Face cache outside the repository. Try retrieval from the command line:

```sh
uv run --env-file .env python -m app.rag.search "How many free ATM withdrawals are included each month?"
uv run --env-file .env python -m app.rag.search --show-all "What temperature should I bake sourdough bread?"
```

The default cutoff is `0.50`, set by `RETRIEVAL_MIN_SIMILARITY`. `--show-all` prints the top current-policy results and their scores regardless of that cutoff.

Skip model-dependent checks with `uv run --env-file .env pytest -m "not model_download"`. To run the small model-backed retrieval check after ingestion, use `uv run --env-file .env pytest -m model_download`.

## Optional full-stack containers

To run the database, backend, and frontend in Compose instead of running the app services locally:

```sh
docker compose --profile full up --build
```

The full profile uses `CONTAINER_DATABASE_URL` to connect to the database service by its Compose hostname.
