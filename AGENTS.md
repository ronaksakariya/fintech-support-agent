# Fintech Support Agent

Portfolio project: AI customer support agent (RAG, tools, safe actions).
Full spec: docs/implementation-plan.md. Read the relevant sections before starting any task.

## Working rules
- Work on ONE spec at a time. Never start the next spec until I say so.
- Before coding a spec: read the plan sections it needs, restate the requirements, list the tasks, and wait for my approval.
- Do only what the current spec requires. The plan's "Out of scope" list is strict.
- Core rule: the LLM decides what to do; deterministic code decides whether it is allowed. Never give the LLM raw SQL or let it supply a user_id.
- Use current stable library versions and check official docs for LangGraph, LangChain, Next.js and pgvector.
- Secrets only in .env; commit .env.example only.
- Before finishing a spec: run its "done when" checks, show me the results, update this file with run and test commands, and commit.

## Specs (plan phases in brackets)
1. Foundation and fake bank (Phases 1-2)
2. Policy knowledge base (Phase 3)
3. Read-only agent (Phase 4)
4. Safe actions (Phase 5)
5. Backend API (Phase 6)
6. Chat UI (Phase 7)
7. Polish and ship (Phase 8)

## Spec 1 commands
- Default local development: `docker compose up -d db`, then run the backend and frontend locally as documented in `README.md`.
- From `backend/`: `cp ../.env .env && uv sync && uv run alembic upgrade head && uv run uvicorn app.main:app --reload`.
- From `frontend/`: `npm install && npm run dev`.
- Optional full stack: `docker compose --profile full up --build` from the repository root.
- Check the API shell: `curl http://localhost:8000/health`.
- From `backend/`, seed or reset demo data with `uv run python -m app.scripts.seed` and `uv run python -m app.scripts.reset`.
- Clear policy rows too: add `--include-policies` to the reset command.
- Run backend checks against the local Compose database, skipping model-backed checks: `cd backend && uv run --env-file .env pytest -m "not model_download"`.

## Spec 2 commands
- Ingest or replace policy chunks from `backend/`: `uv run --env-file .env python -m app.rag.ingest`.
- Try retrieval: `uv run --env-file .env python -m app.rag.search "your question"`; use `--show-all` to inspect scores below the cutoff.
- Skip model-backed retrieval checks: `uv run --env-file .env pytest -m "not model_download"`.
- Run model-backed retrieval checks after ingestion: `uv run --env-file .env pytest -m model_download`.
- For Render, set `EMBEDDING_MODEL=gemini-embedding-2`, `EMBEDDING_DIM=1024`, and `GEMINI_API_KEY`. Run `uv run --locked --no-default-groups --env-file .env.deploy alembic upgrade head` and `uv run --locked --no-default-groups --env-file .env.deploy python -m app.rag.ingest` against the deployment database. Run `uv run --env-file .env pytest tests/test_gemini_embeddings.py -q` against the disposable test database for the Gemini SDK and policy retrieval checks.

## Spec 3 commands
- Start a new CLI conversation from `backend/`: `uv run --env-file .env python -m app.agent.cli --user-id <demo-user-uuid>`.
- Resume a conversation with the printed checkpoint thread ID: add `--thread-id <thread-id>`.
- Configure Groq with `GROQ_API_KEY`; configure tracing with both `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY`. Missing Langfuse credentials disable tracing with a warning.
- Run agent tool and checkpoint checks from `backend/`: `uv run --env-file .env pytest tests/test_agent_read_tools.py -q`.

## Spec 4 commands
- In the CLI, `yes` approves a displayed write confirmation and `no` declines it. Other text cancels the pending write and starts a new turn with that text.
- The supported actions are card blocking, complaints on eligible transactions, and support tickets. Only one write action is processed per turn; each decision is audited.
- Run safe-action tests against the local Compose database from `backend/`: `uv run --env-file .env pytest tests/test_agent_safe_actions.py -q`.

## Spec 5 commands
- Set `JWT_SECRET` in `backend/.env` to a random value of at least 32 bytes; `JWT_EXPIRE_MINUTES` defaults to 60.
- Run the local API from `backend/`: `uv run --env-file .env uvicorn app.main:app --reload`.
- Run API authentication, thread ownership, rate limit, masking and SSE tests from `backend/`: `uv run --env-file .env pytest tests/test_api.py -q`.

## Spec 6 commands
- With the local API running, start the UI from `frontend/` with `npm run dev` and open `http://localhost:3000`.
- From `frontend/`, run `npm run lint`, `npm run typecheck`, `npm test` and `npm run build`.
- Run `npm run test:e2e` for the Playwright suite with mocked API responses. Install Chromium if needed with `npx playwright install --only-shell chromium`.
- Run `npm run test:e2e -- states.spec.ts` for the Meridian picker, customer switching, and recovery states. After changing policy branding, re-ingest the local policies and run the Spec 2 retrieval checks.
- Provide the user with manual checks for the live chat flows in section 17 of the plan.

## Phase 0 demo bank commands
- In `backend/`, run `uv run alembic upgrade head`. Existing seeded installations can select a demo again without a global reset. Use `uv run python -m app.scripts.seed` only to initialize or intentionally replace all demo bank data.
- Point both database URLs at a disposable migrated and seeded test database for integration tests. The seed round-trip test truncates bank records. Run `uv run --env-file .env pytest tests/test_seed.py tests/test_reset.py tests/test_postgres_seed_round_trip.py tests/test_api.py tests/test_agent_read_tools.py tests/test_agent_safe_actions.py -q`.
- Run the Spec 6 frontend checks. For a single visitor reset, use **Reset demo** in the account panel.

## Phase 1 financial reporting commands
- The API and CLI default to `openai/gpt-oss-120b`. Restart the backend after changing `LLM_MODEL`.
- From `backend/`, run `uv run --env-file .env pytest tests/test_financials.py tests/test_phase_one.py tests/test_provider.py tests/test_api.py -q`. Use a seeded, disposable PostgreSQL database for both `DATABASE_URL` and `TEST_DATABASE_URL` so the API and checkpointer use the same database. The complete suite includes a reset test.
- Run offline checks with `uv run --env-file .env pytest -m "not model_download and not live_groq"`. After policy ingestion run `uv run --env-file .env pytest -m model_download`. The planner tests use a mocked Groq transport.
- For live manual checks, see `docs/phase-1-manual-tests.md`.
- From `backend/`, run the focused complaint history, pagination and citation checks with `uv run --env-file .env pytest tests/test_phase_one.py tests/test_api.py tests/test_agent_read_tools.py tests/test_policy_retrieval.py -q` after seeding the disposable database and ingesting policies.

### Phase 1 conversation checks
- Read [the behaviour contract](docs/phase-1-behaviour.md). Run `uv run --env-file .env pytest tests/test_memory.py tests/test_conversations.py tests/test_provider.py tests/test_api.py -m "not model_download" -q` from `backend/` with both database URLs set to the same disposable, seeded database.
- Apply the optional ticket payment column from `backend/` with `uv run alembic upgrade head`. Existing tickets remain unlinked. Run `uv run --env-file .env pytest tests/test_tool_coverage.py -q` against the disposable database for ticket history, reference handling, card and complaint filters, and independent pagination.
- After policy ingestion, the optional `DEMOPAY_GROQ_TEST=1 uv run --env-file .env pytest -m live_groq -q -s` uses the configured Groq key and quota. The ticket history replay allows up to 8 requests, memory up to 7 and support up to 11. Add `-k ticket_history` to run only the ticket replay. Keep it disabled in ordinary test runs.

## Phase 2 transaction investigation
- Read `docs/phase-2-investigation.md` for the duplicate rule, category baseline and selection behaviour.
- With both database URLs pointing at a migrated disposable database, run `uv run --env-file .env pytest tests/test_investigation.py -q` from `backend/`.
- With a seeded test API running and policies ingested, run `DEMOPAY_LIVE=1 npm run test:e2e -- investigation-live.spec.ts --workers=1` from `frontend/` for the live browser replay. It uses Groq quota and creates a complaint for an isolated demo visitor.

## Phase 4 failure recovery
- From `backend/`, run `uv run alembic upgrade head` before using chat against an existing database. The migration adds confirmation receipts and needs no reseed.
- Point both database URLs at a migrated, seeded disposable PostgreSQL database. Run `uv run --env-file .env pytest -m "not model_download and not live_groq" -q` from `backend/` for the API, provider and earlier phase regressions.
- Run `uv run --env-file .env pytest tests/test_provider.py -q` from `backend/` to simulate Gemini 503 recovery and confirm the retry limit without using API quota.
- Run the Spec 6 frontend checks. `frontend/e2e/states.spec.ts` simulates a lost reply, a saved approval whose response was lost, and a pending approval that requires a new click.

## Phase 3 guardrails
- Write confirmations require the ID shown in the pending confirmation and an explicit approve or cancel decision. Use a new chat for a confirmation that predates this version.
- From `backend/`, run `uv run --env-file .env pytest tests/test_guardrails.py tests/test_agent_safe_actions.py tests/test_api.py tests/test_investigation.py -q` with both database URLs set to the same migrated disposable database.
- Run the Phase 1 live conversation replay after policy ingestion and the Phase 2 Playwright replay with `DEMOPAY_LIVE=1` against a seeded test API. The regular frontend test suite uses simulated responses.
