"""Application settings, read from environment variables (and the repo-root `.env` in `main`)."""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

from pydantic import BaseModel, Field, SecretStr

REPO_ROOT = Path(__file__).resolve().parents[1]


class Settings(BaseModel):
    anthropic_api_key: SecretStr | None = None
    # Only for offline tests and demos against a local mock Messages API.
    anthropic_base_url: str | None = None
    model: str = "claude-sonnet-5-5"
    log_level: str = "INFO"
    cors_origin: str = "http://localhost:3001"

    max_files: int = Field(default=5, ge=1, le=5)
    max_file_mb: float = 50
    max_total_mb: float = 200
    max_columns: int = 200
    max_rows: int = 2_000_000

    query_timeout_s: float = 15
    duckdb_memory_limit: str = "512MB"
    duckdb_threads: int = 2
    agent_row_cap: int = 100
    ui_row_cap: int = 500
    chart_row_cap: int = 200
    max_sql_chars: int = 20_000

    workspace_ttl_min: float = 60
    max_workspaces: int = 20
    sweep_interval_s: float = 60
    agent_max_turns: int = 20
    ai_suggestions: bool = True


# Settings that can be overridden by an environment variable of the same name in upper case.
_ENV_FIELDS = (
    "anthropic_api_key",
    "anthropic_base_url",
    "model",
    "log_level",
    "cors_origin",
    "max_file_mb",
    "max_total_mb",
    "max_columns",
    "max_rows",
    "query_timeout_s",
    "duckdb_memory_limit",
    "duckdb_threads",
    "workspace_ttl_min",
    "max_workspaces",
    "agent_max_turns",
    "ai_suggestions",
)


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    """Build settings from an environment mapping (defaults to `os.environ`)."""
    source = os.environ if env is None else env
    values = {name: source[name.upper()] for name in _ENV_FIELDS if source.get(name.upper())}
    return Settings.model_validate(values)
