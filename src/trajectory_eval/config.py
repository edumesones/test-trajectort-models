"""Runtime configuration from environment variables (see .env.example)."""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Agent LLM (OpenRouter, OpenAI-compatible)
    openrouter_api_key: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    agent_model: str = "openai/gpt-4o-mini"
    agent_max_steps: int = 8

    # Judge (Vercel AI Gateway, Decisions API — not chat completions)
    ai_gateway_api_key: str = ""  # on Vercel, VERCEL_OIDC_TOKEN can be used instead
    ai_gateway_base_url: str = "https://ai-gateway.vercel.sh/v1"
    judge_model: str = "langchain/raven-1"  # served via the Decisions API: POST {base}/decisions

    # Storage: Postgres on Neon in prod; sqlite works for local dev and tests
    database_url: str = "sqlite:///./trajectory_eval.db"

    # Optional login (docs/internal-auth.md). Off: the API is public, keyed by client IP.
    auth_enabled: bool = False
    internal_api_secret: str = ""  # HMAC key shared with Next.js; required when auth is on

    # Abuse protection: per client (user when auth is on, else IP) and global spend
    rate_limit_per_hour: int = 20  # runs per client per rolling hour; 0 disables
    daily_budget_usd: float = 0.0  # agent cost across all users per UTC day; 0 disables
    ip_hash_salt: str = ""  # set a long random value in production
    request_timeout_s: float = 60.0

    # Operations
    log_level: str = "INFO"
    expose_docs: bool = True  # /api/py/docs and /openapi.json; always hidden when auth is on


@lru_cache
def get_settings() -> Settings:
    return Settings()
