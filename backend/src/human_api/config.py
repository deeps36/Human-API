from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="HUMAN_API_", extra="ignore")

    database_url: str = "postgresql+psycopg://human_api:human_api@localhost:5432/human_api"
    cors_origins: list[str] = ["http://localhost:5173"]


settings = Settings()
