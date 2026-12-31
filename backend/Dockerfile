FROM python:3.12-slim AS runtime

WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
RUN pip install --no-cache-dir uv && uv sync --frozen --no-default-groups --no-install-project
COPY . .
RUN uv sync --frozen --no-default-groups
EXPOSE 8000
CMD ["/app/.venv/bin/uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

FROM runtime AS local
RUN uv sync --frozen --no-default-groups --group local-embeddings

FROM runtime AS production
ENV EMBEDDING_MODEL=gemini-embedding-2 LLM_MODEL=gemini-3.5-flash-lite
