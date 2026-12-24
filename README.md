# Fintech Support Agent

The project has a deterministic fake bank, a policy knowledge base, and a support API with guarded, confirmation-based agent actions. The chat UI is added in a later spec.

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

## Support agent CLI

Set `GROQ_API_KEY` in the untracked root `.env` and copy it to `backend/.env`. The default model is `openai/gpt-oss-20b`; override it with `LLM_MODEL`. Langfuse tracing runs when both Langfuse keys are configured and is disabled with a warning otherwise.

After seeding the database and ingesting policies, find a demo account ID with a local SQL client:

```sql
SELECT id, name FROM users ORDER BY name;
```

From `backend/`, start a new CLI conversation or resume one by reusing its printed thread ID:

```sh
uv run --env-file .env python -m app.agent.cli --user-id <demo-user-uuid>
uv run --env-file .env python -m app.agent.cli --user-id <demo-user-uuid> --thread-id <thread-id>
```

The CLI uses PostgreSQL checkpoints. Read tools scope data to the supplied `--user-id`. The agent can block a card, raise a complaint, or open a support ticket after showing a database-backed confirmation; type `yes` to approve or `no` to cancel. Any other text cancels the pending action and is handled as a new message. Only one write action runs per turn. Applied actions and rejections are recorded in `audit_log`.

Run the safe-action tests, including their real-Postgres checks, from `backend/`:

```sh
uv run --env-file .env pytest tests/test_agent_safe_actions.py -q
```

## Backend API

Set `JWT_SECRET` in the untracked `.env` (use `openssl rand -hex 32`) and copy it to `backend/.env`. The default token lifetime is 60 minutes. From `backend/`, start FastAPI with `uv run --env-file .env uvicorn app.main:app --reload`.

The API exposes `GET /demo-users`, `POST /auth/demo-login`, authenticated `GET /me`, and authenticated `POST /chat/stream` and `/chat/resume`. Chat endpoints stream `token`, `sources`, `tool_status`, `confirmation_required`, `done`, and `error` SSE events. Threads are namespaced to the authenticated user. Chat requests are limited to 4,000 characters and 30 requests per user per minute; override with `API_MESSAGE_MAX_CHARS` and `API_RATE_LIMIT_PER_MINUTE`.

Example login and account lookup:

```sh
curl http://localhost:8000/demo-users
curl -X POST http://localhost:8000/auth/demo-login \
  -H 'Content-Type: application/json' \
  -d '{"user_id":"PASTE_DEMO_USER_UUID"}'
curl http://localhost:8000/me -H 'Authorization: Bearer PASTE_ACCESS_TOKEN'
```

Run API tests against PostgreSQL with `uv run --env-file .env pytest tests/test_api.py -q`. They use a fake model for streaming checks, so no Groq request is made.

## Optional full-stack containers

To run the database, backend, and frontend in Compose instead of running the app services locally:

```sh
docker compose --profile full up --build
```

The full profile uses `CONTAINER_DATABASE_URL` to connect to the database service by its Compose hostname.
