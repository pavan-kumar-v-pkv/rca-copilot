"""
Typed application settings.

Every value is read from an environment variable or from the git-ignored
`.env` file, never hard-coded. See docs/secrets.md for the rules.
"""

from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# The LLM backends the project can call. "ollama" runs on this laptop for free;
# the hosted providers are the fallback for calls a small local model handles badly.
LLMProvider = Literal["ollama", "anthropic", "openai"]


class Settings(BaseSettings):
    """
    All runtime configuration for RCA Copilot.

    Field names map to environment variables case-insensitively,
    so ANTHROPIC_API_KEY fills `anthropic_api_key`.
    """

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    llm_primary: LLMProvider = "ollama"
    llm_fallback: LLMProvider | None = "anthropic"

    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str | None = None

    # --- Secrets: SecretStr prints as '**********' so keys never leak into logs ---
    anthropic_api_key: SecretStr | None = None
    openai_api_key: SecretStr | None = None

    postgres_dsn: str = "postgresql://rca:rca@localhost:5432/rca"
    prometheus_url: str = "http://localhost:9090"

    # Where the OpenTelemetry Demo is cloned. Relative paths are resolved from the
    # directory you run commands in, which is normally this repo's root
    otel_demo_dir: Path = Path("../opentelemetry-demo")

    # The demo release whose images we run (DEMO_VERSION in the demo's .env.override).
    # Stored on every incident label so results can be traced back to exact images.
    otel_demo_version: str = "3.2.0"
    # Where ground-truth labels for injected faults are appended, one JSON per line
    labels_path: Path = Path("data/incidents/labels.jsonl")
    # Where every incident is stored in the common recorded format (ADR-0003).
    recorded_dir: Path = Path("data/recorded")
    # Where RCAEval downloads live: cases.parquet plus one folder per case.
    rcaeval_dir: Path = Path("data/rcaeval")
    llm_monthly_budget_usd: float = 20.0


def get_settings() -> Settings:
    """
    Build settings from the current environment (and .env, if present).
    """
    return Settings()
