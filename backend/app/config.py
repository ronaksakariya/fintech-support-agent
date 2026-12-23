from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "postgresql+asyncpg://fintech:fintech-local@localhost:5432/fintech_support"
    embedding_model: str = "BAAI/bge-m3"
    embedding_dim: int = Field(default=1024, gt=0)
    retrieval_top_k: int = Field(default=4, gt=0)
    retrieval_min_similarity: float = Field(default=0.50, ge=0.0, le=1.0)
    groq_api_key: SecretStr | None = None
    llm_model: str = "openai/gpt-oss-20b"
    max_tool_loops: int = Field(default=8, ge=1, le=32)
    langfuse_public_key: str | None = None
    langfuse_secret_key: SecretStr | None = None
    langfuse_host: str | None = None

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
