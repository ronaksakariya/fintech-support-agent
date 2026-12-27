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
- Provide the user with manual checks for the live chat flows in section 17 of the plan.

## Phase 0 demo bank commands
- In `backend/`, run `uv run alembic upgrade head`. Existing seeded installations can select a demo again without a global reset. Use `uv run python -m app.scripts.seed` only to initialize or intentionally replace all demo bank data.
- Point both database URLs at a disposable migrated and seeded test database for integration tests. The seed round-trip test truncates bank records. Run `uv run --env-file .env pytest tests/test_seed.py tests/test_reset.py tests/test_postgres_seed_round_trip.py tests/test_api.py tests/test_agent_read_tools.py tests/test_agent_safe_actions.py -q`.
- Run the Spec 6 frontend checks. For a single visitor reset, use **Reset demo** in the account panel.
