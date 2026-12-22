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
uv run --env-file .env pytest
```

The root `.env` points `DATABASE_URL` and `TEST_DATABASE_URL` at the host-published PostgreSQL port. The test suite includes a seed-reset-seed round-trip against that database.

## Optional full-stack containers

To run the database, backend, and frontend in Compose instead of running the app services locally:

```sh
docker compose --profile full up --build
```

The full profile uses `CONTAINER_DATABASE_URL` to connect to the database service by its Compose hostname.
