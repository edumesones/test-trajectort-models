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

    # Abuse protection for the public endpoint (no auth)
    rate_limit_per_hour: int = 20
    ip_hash_salt: str = ""  # set a long random value in production
    request_timeout_s: float = 60.0


@lru_cache
def get_settings() -> Settings:
    return Settings()
