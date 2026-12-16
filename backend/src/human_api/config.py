from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="HUMAN_API_", extra="ignore")

    database_url: str = "postgresql+psycopg://human_api:human_api@localhost:5432/human_api"
    cors_origins: list[str] = ["http://localhost:5173"]

    # Extraction: "heuristic" runs offline; "claude" uses the Claude API and falls back
    # to the heuristic if the API fails.
    llm_provider: Literal["heuristic", "claude"] = "heuristic"
    claude_model: str = "claude-opus-5-5"
    claude_effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    extraction_max_attempts: int = 3

    # "langgraph": intake and approval run as LangGraph graphs (approval is checkpointed
    # to `checkpoint_path` and survives restarts); "loop": the plain Python loop.
    orchestrator: Literal["loop", "langgraph"] = "langgraph"
    checkpoint_path: str = "checkpoints.sqlite"

    seed_demo_threads: bool = True
    # "memory": in-process hybrid index; "pgvector": pgvector + PostgreSQL full-text search.
    retrieval_backend: Literal["memory", "pgvector"] = "memory"
    duplicate_strong: float = 0.55
    duplicate_possible: float = 0.40

    jwt_secret: str = "dev-only-change-me-in-production-0123456789"
    jwt_ttl_minutes: int = 12 * 60


settings = Settings()
