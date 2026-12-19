"""Offline unit tests for ingest.run_ingest LightRAG orchestration and CLI flags."""

from __future__ import annotations

from pathlib import Path
import socket
import subprocess
import sys
from typing import Any
import urllib.request

import pytest

import ingest.rag_index as rag_index
from ingest.rag_index import RagIngestResult
import ingest.run_ingest as run_ingest_mod
from ogr.config import Settings


def _make_settings(tmp_path: Path, api_key: str = "sk-test-valid-key") -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        inbox_dir=tmp_path / "inbox",
        ollama_host="http://127.0.0.1:1",
        embed_model="nomic-embed-text",
        query_llm_model="qwen3:8b",
        ollama_num_ctx=16384,
        ollama_temp=0.1,
        ollama_keep_alive="5m",
        ingest_llm_base_url="https://api.example-llm.test/v1",
        ingest_llm_api_key=api_key,
        ingest_llm_model="deepseek-chat",
        rclone_remote="remote:ogr-data",
    )


def test_run_ingest_orchestrates_fts_and_rag_with_superseded_cleanup_and_dedup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _make_settings(tmp_path)
    (settings.inbox_dir / "energy").mkdir(parents=True)
    solar = settings.inbox_dir / "energy" / "solar.md"
    solar.write_text("## Solar\nInitial 4,000 ft MSL guidance.", encoding="utf-8")

    rag_calls: list[dict[str, Any]] = []

    async def fake_ingest_documents(
        paths: list[Path],
        *,
        settings: Settings | None = None,
        superseded_doc_ids: list[str] | None = None,
    ) -> RagIngestResult:
        rag_calls.append(
            {
                "paths": list(paths),
                "superseded_doc_ids": list(superseded_doc_ids or []),
            }
        )
        return RagIngestResult(
            ingested=len(paths),
            failed=0,
            deleted=len(superseded_doc_ids or []),
            errors=(),
        )

    monkeypatch.setattr(rag_index, "ingest_documents", fake_ingest_documents)

    first = run_ingest_mod.run_ingest(settings)
    assert (first.ingested, first.updated, first.skipped, first.failed) == (1, 0, 0, 0)
    assert (first.rag_ingested, first.rag_failed, first.rag_deleted) == (1, 0, 0)
    assert first.rag_error is None
    assert len(rag_calls) == 1
    first_doc_id = rag_calls[0]["paths"][0].stem.split("_", 1)[0]

    # Unchanged SHA-256 re-run must skip LightRAG completely
    second = run_ingest_mod.run_ingest(settings)
    assert (second.ingested, second.updated, second.skipped, second.failed) == (0, 0, 1, 0)
    assert (second.rag_ingested, second.rag_failed, second.rag_deleted) == (0, 0, 0)
    assert len(rag_calls) == 1

    # Updated file must pass superseded doc_id to LightRAG cleanup
    solar.write_text("## Solar\nUpdated 4,000 ft MSL guidance.", encoding="utf-8")
    third = run_ingest_mod.run_ingest(settings)
    assert (third.ingested, third.updated, third.skipped, third.failed) == (0, 1, 0, 0)
    assert (third.rag_ingested, third.rag_failed, third.rag_deleted) == (1, 0, 1)
    assert len(rag_calls) == 2
    assert rag_calls[1]["superseded_doc_ids"] == [first_doc_id]


@pytest.mark.parametrize("bad_key", ["", "   ", "your_api_key_here"])
def test_run_ingest_missing_or_placeholder_api_key_returns_actionable_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    bad_key: str,
) -> None:
    (tmp_path / "inbox" / "medical").mkdir(parents=True)
    (tmp_path / "inbox" / "medical" / "kit.txt").write_text(
        "Sterile gauze pads.", encoding="utf-8"
    )
    monkeypatch.setenv("OGR_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OGR_INBOX_DIR", str(tmp_path / "inbox"))
    monkeypatch.setenv("INGEST_LLM_API_KEY", bad_key)
    monkeypatch.chdir(tmp_path)

    exit_code = run_ingest_mod.main([])
    captured = capsys.readouterr()

    assert exit_code == 1
    assert "INGEST_LLM_API_KEY" in captured.err
    assert "--fts-only" in captured.err
    assert "Traceback" not in captured.err


def test_run_ingest_fts_only_cli_and_flag_make_zero_network_calls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "inbox" / "construction").mkdir(parents=True)
    (tmp_path / "inbox" / "construction" / "wall.md").write_text(
        "## Framing\n2x6 studs at 16 inches OC.", encoding="utf-8"
    )
    monkeypatch.setenv("OGR_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OGR_INBOX_DIR", str(tmp_path / "inbox"))
    monkeypatch.delenv("INGEST_LLM_API_KEY", raising=False)
    monkeypatch.chdir(tmp_path)

    def _forbid_network(*args: object, **kwargs: object) -> object:
        raise AssertionError("FTS-only ingest attempted network access")

    monkeypatch.setattr(socket, "create_connection", _forbid_network)
    monkeypatch.setattr(urllib.request, "urlopen", _forbid_network)

    exit_code = run_ingest_mod.main(["--fts-only"])
    assert exit_code == 0


def test_run_ingest_retries_failed_lightrag_documents_on_unchanged_rerun(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _make_settings(tmp_path)
    (settings.inbox_dir / "field").mkdir(parents=True)
    (settings.inbox_dir / "field" / "handbook.md").write_text(
        "## Patrol\nThe PL leads the patrol.", encoding="utf-8"
    )

    rag_calls: list[list[Path]] = []

    async def fake_ingest_documents(
        paths: list[Path],
        *,
        settings: Settings | None = None,
        superseded_doc_ids: list[str] | None = None,
    ) -> RagIngestResult:
        rag_calls.append(list(paths))
        return RagIngestResult(ingested=len(paths), failed=0, deleted=0, errors=())

    monkeypatch.setattr(rag_index, "ingest_documents", fake_ingest_documents)

    first = run_ingest_mod.run_ingest(settings)
    assert first.ingested == 1
    assert len(rag_calls) == 1
    normalized_path = rag_calls[0][0]
    doc_id = normalized_path.stem.split("_", 1)[0]

    # Simulate a LightRAG extraction failure recorded in doc_status
    settings.lightrag_store_dir.mkdir(parents=True, exist_ok=True)
    (settings.lightrag_store_dir / "kv_store_doc_status.json").write_text(
        f'{{"{doc_id}": {{"status": "failed", "metadata": {{}}}}}}',
        encoding="utf-8",
    )

    second = run_ingest_mod.run_ingest(settings)
    assert (second.ingested, second.updated, second.skipped, second.failed) == (0, 0, 1, 0)
    assert second.rag_ingested == 1
    assert len(rag_calls) == 2
    assert rag_calls[1] == [normalized_path]

    # A failed duplicate stub record must not trigger a retry
    (settings.lightrag_store_dir / "kv_store_doc_status.json").write_text(
        '{"dup-other": {"status": "failed", "metadata": {"is_duplicate": true}}}',
        encoding="utf-8",
    )
    third = run_ingest_mod.run_ingest(settings)
    assert third.rag_ingested == 0
    assert len(rag_calls) == 2

    # A stuck "processing" record from an interrupted run should also be retried
    (settings.lightrag_store_dir / "kv_store_doc_status.json").write_text(
        f'{{"{doc_id}": {{"status": "processing", "metadata": {{}}}}}}',
        encoding="utf-8",
    )
    fourth = run_ingest_mod.run_ingest(settings)
    assert (fourth.ingested, fourth.updated, fourth.skipped, fourth.failed) == (0, 0, 1, 0)
    assert fourth.rag_ingested == 1
    assert len(rag_calls) == 3
    assert rag_calls[2] == [normalized_path]


def test_run_ingest_cli_help_lists_fts_only() -> None:
    proc = subprocess.run(
        [sys.executable, "-m", "ingest.run_ingest", "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert "--fts-only" in proc.stdout
