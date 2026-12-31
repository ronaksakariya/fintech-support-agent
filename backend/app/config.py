from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


GEMINI_EMBEDDING_MODEL = "gemini-embedding-2"


class Settings(BaseSettings):
    database_url: str = "postgresql+asyncpg://fintech:fintech-local@localhost:5432/fintech_support"
    embedding_model: str = "BAAI/bge-m3"
    embedding_dim: int = Field(default=1024, gt=0)
    retrieval_top_k: int = Field(default=4, gt=0)
    retrieval_min_similarity: float | None = Field(default=None, ge=0.0, le=1.0)
    groq_api_key: SecretStr | None = None
    gemini_api_key: SecretStr | None = None
    planner_token_budget: int = Field(default=4096, ge=3584, le=131072)
    llm_model: str = "openai/gpt-oss-120b"
    jwt_secret: SecretStr | None = None
    jwt_expire_minutes: int = Field(default=60, gt=0, le=1440)
    frontend_origin: str = "http://localhost:3000"
    api_message_max_chars: int = Field(default=4000, gt=0)
    api_rate_limit_per_minute: int = Field(default=30, gt=0)
    max_tool_loops: int = Field(default=8, ge=1, le=32)
    langfuse_public_key: str | None = None
    langfuse_secret_key: SecretStr | None = None
    langfuse_host: str | None = None

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @property
    def uses_gemini(self) -> bool:
        return self.llm_model.startswith("gemini-")

    @property
    def uses_gemini_embeddings(self) -> bool:
        return self.embedding_model == GEMINI_EMBEDDING_MODEL

    @property
    def policy_similarity_threshold(self) -> float:
        if self.retrieval_min_similarity is not None:
            return self.retrieval_min_similarity
        return 0.60 if self.uses_gemini_embeddings else 0.50


settings = Settings()
