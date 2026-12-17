"""Shared configuration loader for Off-Grid RAG (ogr and ingest)."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path

from dotenv import dotenv_values

DEFAULT_DATA_DIR = "./data"
DEFAULT_INBOX_DIR = "./inbox"
DEFAULT_OLLAMA_HOST = "http://localhost:11434"
DEFAULT_EMBED_MODEL = "nomic-embed-text"
DEFAULT_QUERY_LLM_MODEL = "qwen3:8b"
DEFAULT_OLLAMA_NUM_CTX = 16384
DEFAULT_OLLAMA_TEMP = 0.1
DEFAULT_OLLAMA_KEEP_ALIVE = "5m"
DEFAULT_INGEST_LLM_BASE_URL = "https://api.deepseek.com/v1"
DEFAULT_INGEST_LLM_API_KEY = ""
DEFAULT_INGEST_LLM_MODEL = "deepseek-chat"
DEFAULT_RCLONE_REMOTE = "remote:ogr-data"


@dataclass(frozen=True)
class Settings:
    """Typed runtime settings shared between on-grid ingest and off-grid CLI."""

    data_dir: Path
    inbox_dir: Path
    ollama_host: str
    embed_model: str
    query_llm_model: str
    ollama_num_ctx: int
    ollama_temp: float
    ollama_keep_alive: str
    ingest_llm_base_url: str
    ingest_llm_api_key: str
    ingest_llm_model: str
    rclone_remote: str

    @property
    def fts_db_path(self) -> Path:
        """Path to the local SQLite FTS5 database."""
        return self.data_dir / "fts.db"

    @property
    def sources_dir(self) -> Path:
        """Path to the normalized Markdown corpus directory."""
        return self.data_dir / "sources"

    @property
    def lightrag_store_dir(self) -> Path:
        """Path to the LightRAG file-based store directory."""
        return self.data_dir / "lightrag_store"


def _resolve_str(
    key: str,
    dotenv_map: dict[str, str | None],
    default: str,
) -> str:
    env_val = os.environ.get(key)
    if env_val is not None and env_val.strip() != "":
        return env_val.strip()
    file_val = dotenv_map.get(key)
    if file_val is not None and file_val.strip() != "":
        return file_val.strip()
    return default


def _resolve_int(
    key: str,
    dotenv_map: dict[str, str | None],
    default: int,
) -> int:
    raw = _resolve_str(key, dotenv_map, str(default))
    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError(f"Invalid integer for {key}: {raw!r}") from exc


def _resolve_float(
    key: str,
    dotenv_map: dict[str, str | None],
    default: float,
) -> float:
    raw = _resolve_str(key, dotenv_map, str(default))
    try:
        return float(raw)
    except ValueError as exc:
        raise ValueError(f"Invalid float for {key}: {raw!r}") from exc


def load_settings(env_file: Path | None = None) -> Settings:
    """Load settings from process environment and .env without mutating os.environ.

    Precedence: non-empty process environment variable > non-empty .env value > default.
    """
    target_env = env_file if env_file is not None else Path(".env")
    dotenv_map: dict[str, str | None] = (
        dict(dotenv_values(target_env)) if target_env.is_file() else {}
    )

    return Settings(
        data_dir=Path(_resolve_str("OGR_DATA_DIR", dotenv_map, DEFAULT_DATA_DIR)),
        inbox_dir=Path(_resolve_str("OGR_INBOX_DIR", dotenv_map, DEFAULT_INBOX_DIR)),
        ollama_host=_resolve_str("OLLAMA_HOST", dotenv_map, DEFAULT_OLLAMA_HOST),
        embed_model=_resolve_str("EMBED_MODEL", dotenv_map, DEFAULT_EMBED_MODEL),
        query_llm_model=_resolve_str(
            "QUERY_LLM_MODEL", dotenv_map, DEFAULT_QUERY_LLM_MODEL
        ),
        ollama_num_ctx=_resolve_int(
            "OLLAMA_NUM_CTX", dotenv_map, DEFAULT_OLLAMA_NUM_CTX
        ),
        ollama_temp=_resolve_float("OLLAMA_TEMP", dotenv_map, DEFAULT_OLLAMA_TEMP),
        ollama_keep_alive=_resolve_str(
            "OLLAMA_KEEP_ALIVE", dotenv_map, DEFAULT_OLLAMA_KEEP_ALIVE
        ),
        ingest_llm_base_url=_resolve_str(
            "INGEST_LLM_BASE_URL", dotenv_map, DEFAULT_INGEST_LLM_BASE_URL
        ),
        ingest_llm_api_key=_resolve_str(
            "INGEST_LLM_API_KEY", dotenv_map, DEFAULT_INGEST_LLM_API_KEY
        ),
        ingest_llm_model=_resolve_str(
            "INGEST_LLM_MODEL", dotenv_map, DEFAULT_INGEST_LLM_MODEL
        ),
        rclone_remote=_resolve_str("RCLONE_REMOTE", dotenv_map, DEFAULT_RCLONE_REMOTE),
    )
