# Meridian — Fintech AI Support Agent

The project has a deterministic fake bank, a policy knowledge base, and a support API with guarded, confirmation-based agent actions. The Next.js chat UI offers ten fictional customer scenarios.

## Live demo

[Try Meridian](https://meridian-fintech-ai.vercel.app) and select **Failed payment (Demo Customer 01)**. Paste this prompt into chat to see Meridian find the debited payment and explain the reversal timeline with a policy citation.

```text
Find my failed debited transaction and explain when I will receive my money back with policy sources.
```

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

The backend reads `.env` from its working directory. In another terminal, start the frontend:

```sh
cd frontend
npm install
npm run dev
```

The API health check is at `http://localhost:8000/health`; the frontend is at `http://localhost:3000`.

## Demo accounts

For an existing seeded database, run `uv run alembic upgrade head` in `backend/`, restart the API and select a customer again. The migration retains existing bank rows. On a new database, run the seed command below once after migrating.

- Selecting a customer creates a private demo with a new account ID. Tabs in one browser profile share the session cookie. Use a private window or another browser profile to try two independent sessions.
- The generator creates 3,330 transactions across ten templates. Nine have 12 months of activity and Customer 08 starts with no history. Customer 10 includes an unusual electronics purchase. Each login generates just the selected profile relative to the current time.
- Transactions distinguish the purchase category, payment method, direction, type and settlement status. Amounts are integer paise. Posted credits increase the balance, unreversed debits reduce it, and a failed payment can still be debited. The sidebar and agent list still return at most ten recent matches.
- **Reset demo** in the account panel restores this visitor’s original scenario, clears their chat, card changes, tickets and complaints, and replaces their session. **New chat** keeps the same bank data. **Switch customer** clears the browser cookie. The API removes expired visitor records and their chat checkpoints in five-minute cleanup cycles. Session lifetime defaults to 60 minutes.
- To check isolation, select Customer 01 in two independent browser sessions, block the card in one and refresh the other. Only the first should show a blocked card. Reset that demo and check that the card is active again.

## Fake bank and tests

Run these commands from `backend/` after copying the root `.env` as shown above:

```sh
uv run python -m app.scripts.seed
uv run python -m app.scripts.reset
uv run python -m app.scripts.reset --include-policies
uv run --env-file .env pytest -m "not model_download"
```

**Both seed and reset replace all bank records**, including active demos. Use the UI for an individual reset. The PostgreSQL round-trip test also replaces bank records. Point both `DATABASE_URL` and `TEST_DATABASE_URL` at a separate migrated and seeded test database before running the suite.

The root `.env` points `DATABASE_URL` and `TEST_DATABASE_URL` at the host-published PostgreSQL port. The normal test command includes the seed-reset-seed round-trip and skips model-backed checks.

## Policy knowledge base

Policy ingestion is explicit; starting the API does not load the model or ingest documents. From `backend/`, install the CPU-only PyTorch dependencies, then ingest the eight Markdown policies:

```sh
uv sync
uv run --env-file .env python -m app.rag.ingest
```

Local BGE-M3 uses the default Hugging Face cache. The Render Docker image uses Gemini Embedding 2. Try retrieval from the command line:

```sh
uv run --env-file .env python -m app.rag.search "How many free ATM withdrawals are included each month?"
uv run --env-file .env python -m app.rag.search --show-all "What temperature should I bake sourdough bread?"
```

The default similarity cutoff is `0.50` for BGE-M3 and `0.60` for Gemini Embedding 2. Override it with `RETRIEVAL_MIN_SIMILARITY`. `--show-all` includes results below the cutoff.

Skip model-dependent checks with `uv run --env-file .env pytest -m "not model_download"`. To run the small model-backed retrieval check after ingestion, use `uv run --env-file .env pytest -m model_download`.

### Render backend

Set the Render Docker service's root to `backend` and its health check to `/health`. Set `PORT=8000`, `DATABASE_URL` to the direct hosted PostgreSQL URL, a fresh `JWT_SECRET`, `GEMINI_API_KEY`, and `FRONTEND_ORIGIN` to the live frontend origin. Use `LLM_MODEL=gemini-3.5-flash-lite`, `EMBEDDING_MODEL=gemini-embedding-2`, and `EMBEDDING_DIM=1024`. Point the frontend's `BACKEND_URL` to the Render HTTPS URL.

From `backend/`, put the hosted database URL and the Gemini embedding settings in an ignored `.env.deploy` file, then run:

```sh
uv run --locked --no-default-groups --env-file .env.deploy alembic upgrade head
uv run --locked --no-default-groups --env-file .env.deploy python -m app.rag.ingest
```

On a fresh database, also run `uv run --locked --no-default-groups --env-file .env.deploy python -m app.scripts.seed` once. When switching models, re-ingest all eight policies so retrieval can find vectors from the selected model.

## Financial reporting in chat

Groq GPT-OSS 120B returns a structured plan. LangGraph validates it, runs account-scoped tools and renders the results. The model receives the current question, compact references, up to three recent question and answer pairs and a rolling summary of older outcomes. The full transcript stays in PostgreSQL. The agent updates the summary locally, with no extra model call. Page navigation and confirmation use checkpointed state and make no model call.

- After a transaction search, ask “What is the total amount?” for the sum, average and range of all matched amounts across pages. This includes failed payments and credits. Ask about spending for completed debit purchases only. Merchant matching ignores case, whitespace differences and accents.
- After listing a single card, “block that” requests confirmation for the same card. If there are multiple cards or the list changed, select a card explicitly.
- Totals cover the complete matching history, with ten transactions per page by default. Asking about spending or balance preserves the page. An explicit new transaction list replaces it.
- Spending includes completed debit purchases before refunds. Cash flow includes posted credits, transfers, withdrawals, failed debits and reversals. Transfers and refunds are separate from earned income.
- Dates use UTC. This month runs through today. Last month and the last N months mean completed calendar months. Last N days includes today. Change percentages use the absolute earlier amount. A zero baseline gives N/A.
- Use “Show transactions on card ending 4111” to filter by card. Copy the full `TX-` reference from the account panel to look up a payment. “Show next trans”, “next tickets” and “previous complaints” keep separate positions.
- Ask “Show complaints raised this month for Metro Foods” to filter by date raised (UTC) and merchant. You can also filter by payment reference.
- Ask “Show my open tickets” for tickets across chats on the same visitor account. To check a ticket or complaint in a new chat, include the full reference and the case type. Switching to a different visitor creates a separate history.
- To link a new support ticket to a payment, select one transaction and ask “Open a ticket for it”. Review the payment before confirming. Existing tickets stay unlinked after the migration. Run `uv run alembic upgrade head` from `backend/` before starting the updated backend.
- Policy replies quote a short excerpt. The web chat displays its document and section in a source chip. The CLI includes the citation in the reply. All write actions require confirmation.
- The planner retries a rate limit at most twice, with at most 60 seconds of total waiting. A long delay or oversized request returns guidance. Provider quotas still apply.

The planner estimates each request against `PLANNER_TOKEN_BUDGET` (default 4,096 tokens). This includes the schema, prompt, context, question and a 1,024-token output allowance. It drops older turns as complete pairs when needed. The rolling summary retains up to six distinct answer highlights. An oversized request gets a shorter-question prompt. Provider limits and actual token counts can differ from this estimate.

[Conversation behaviour](docs/phase-1-behaviour.md) · [Copyable manual checks](docs/phase-1-manual-tests.md)

The agent keeps the current subject, report, payment choices, complaint history and ticket reference in the conversation checkpoint. A question like “What is its status?” after complaint history checks the current complaint record. An explicit payment question checks the linked payment. Ambiguous selections need a row or more detail. A repeated open complaint returns its original reference. The planner can correct an invalid proposal once before execution. Logs include task names, failure categories and token counts. Optional Langfuse tracing masks span payloads.

For the automated replay, point both database URLs at the same disposable, seeded PostgreSQL database. From `backend/`, run `uv run --env-file .env pytest tests/test_memory.py tests/test_conversations.py tests/test_tool_coverage.py -m "not model_download" -q` for all ten profiles with scripted plans. For an optional live replay, ingest policies first and run `DEMOPAY_GROQ_TEST=1 uv run --env-file .env pytest -m live_groq -q -s`. This sends fictional questions and compact context to Groq. The ticket history replay uses up to eight requests, memory up to seven and support up to eleven. The ordinary suite skips live replays.

## Support agent CLI

Set `GROQ_API_KEY` in the untracked root `.env` and copy it to `backend/.env`. The default model is `openai/gpt-oss-120b`; override it with `LLM_MODEL`. Langfuse tracing runs when both Langfuse keys are configured and is disabled with a warning otherwise.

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

The API exposes `GET /demo-users`, `POST /auth/demo-login`, authenticated `POST /auth/demo-reset`, `GET /me`, and authenticated `POST /chat/stream` and `/chat/resume`. Chat endpoints stream `token`, `sources`, `tool_status`, `confirmation_required`, `done`, and `error` SSE events. Threads are namespaced to the authenticated user. Chat requests are limited to 4,000 characters and 30 requests per user per minute; override with `API_MESSAGE_MAX_CHARS` and `API_RATE_LIMIT_PER_MINUTE`.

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
