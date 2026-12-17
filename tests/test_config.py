"""Unit tests for ogr.config."""

from __future__ import annotations

from pathlib import Path

import pytest

from ogr.config import Settings, load_settings

CONFIG_KEYS = (
    "OGR_DATA_DIR",
    "OGR_INBOX_DIR",
    "OLLAMA_HOST",
    "EMBED_MODEL",
    "QUERY_LLM_MODEL",
    "OLLAMA_NUM_CTX",
    "OLLAMA_TEMP",
    "OLLAMA_KEEP_ALIVE",
    "INGEST_LLM_BASE_URL",
    "INGEST_LLM_API_KEY",
    "INGEST_LLM_MODEL",
    "RCLONE_REMOTE",
)


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Clear all OGR config env vars and point cwd to an isolated tmp_path."""
    for key in CONFIG_KEYS:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_load_settings_defaults(clean_env: Path) -> None:
    settings = load_settings(env_file=clean_env / "missing.env")

    assert isinstance(settings, Settings)
    assert settings.data_dir == Path("./data")
    assert settings.inbox_dir == Path("./inbox")
    assert settings.ollama_host == "http://localhost:11434"
    assert settings.embed_model == "nomic-embed-text"
    assert settings.query_llm_model == "qwen3:8b"
    assert settings.ollama_num_ctx == 16384
    assert isinstance(settings.ollama_num_ctx, int)
    assert settings.ollama_temp == pytest.approx(0.1)
    assert isinstance(settings.ollama_temp, float)
    assert settings.ollama_keep_alive == "5m"
    assert settings.ingest_llm_base_url == "https://api.deepseek.com/v1"
    assert settings.ingest_llm_api_key == ""
    assert settings.ingest_llm_model == "deepseek-chat"
    assert settings.rclone_remote == "remote:ogr-data"


def test_derived_paths(clean_env: Path) -> None:
    custom_data = clean_env / "custom_data"
    env_file = clean_env / ".env"
    env_file.write_text(f"OGR_DATA_DIR={custom_data}\n", encoding="utf-8")

    settings = load_settings(env_file=env_file)

    assert settings.fts_db_path == custom_data / "fts.db"
    assert settings.sources_dir == custom_data / "sources"
    assert settings.lightrag_store_dir == custom_data / "lightrag_store"


def test_env_file_and_process_env_precedence(
    clean_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_file = clean_env / ".env"
    env_file.write_text(
        "\n".join(
            [
                "OGR_DATA_DIR=./from_dotenv",
                "OLLAMA_NUM_CTX=8192",
                "OLLAMA_TEMP=0.25",
                "QUERY_LLM_MODEL=llama3.1:8b",
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("OLLAMA_NUM_CTX", "32768")
    monkeypatch.setenv("QUERY_LLM_MODEL", "gemma4:12b")

    settings = load_settings(env_file=env_file)

    assert settings.data_dir == Path("./from_dotenv")
    assert settings.ollama_num_ctx == 32768
    assert settings.ollama_temp == pytest.approx(0.25)
    assert settings.query_llm_model == "gemma4:12b"


def test_invalid_numeric_values_raise(
    clean_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OLLAMA_NUM_CTX", "not-an-int")
    with pytest.raises(ValueError, match="OLLAMA_NUM_CTX"):
        load_settings(env_file=clean_env / "missing.env")

    monkeypatch.delenv("OLLAMA_NUM_CTX", raising=False)
    monkeypatch.setenv("OLLAMA_TEMP", "not-a-float")
    with pytest.raises(ValueError, match="OLLAMA_TEMP"):
        load_settings(env_file=clean_env / "missing.env")
