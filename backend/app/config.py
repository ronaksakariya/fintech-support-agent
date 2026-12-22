from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "postgresql+asyncpg://fintech:fintech-local@localhost:5432/fintech_support"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
