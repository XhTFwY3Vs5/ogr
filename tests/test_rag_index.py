"""Offline unit tests for ogr.embeddings and ingest.rag_index."""

from __future__ import annotations

import asyncio
import inspect
import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

import ingest.rag_index as rag_index
import ogr.embeddings as embeddings_mod
from ogr.config import Settings


def _make_settings(tmp_path: Path, api_key: str = "sk-test-secret-12345") -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        inbox_dir=tmp_path / "inbox",
        ollama_host="http://127.0.0.1:11434",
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


def test_local_embedding_func_contract_and_zero_cloud_deps(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[dict[str, Any]] = []

    class FakeOllamaAsyncClient:
        def __init__(self, host: str) -> None:
            self.host = host

        async def embed(
            self,
            *,
            model: str,
            input: list[str],
            keep_alive: str | float | None = None,
        ) -> SimpleNamespace:
            calls.append(
                {
                    "host": self.host,
                    "model": model,
                    "input": input,
                    "keep_alive": keep_alive,
                }
            )
            vectors = [[0.25] * 768 for _ in input]
            return SimpleNamespace(embeddings=vectors)

    monkeypatch.setattr(embeddings_mod.ollama, "AsyncClient", FakeOllamaAsyncClient)

    settings = _make_settings(tmp_path)
    embed_func = embeddings_mod.build_local_embedding_func(settings)

    assert embed_func.embedding_dim == 768
    assert embed_func.max_token_size == 8192
    assert embed_func.model_name == "nomic-embed-text"

    result = asyncio.run(embed_func.func(["alpha", "beta"]))
    assert isinstance(result, np.ndarray)
    assert result.dtype == np.float32
    assert result.shape == (2, 768)
    assert calls == [
        {
            "host": "http://127.0.0.1:11434",
            "model": "nomic-embed-text",
            "input": ["alpha", "beta"],
            "keep_alive": "5m",
        }
    ]

    empty_result = asyncio.run(embed_func.func([]))
    assert isinstance(empty_result, np.ndarray)
    assert empty_result.shape == (0, 768)

    # Confirm ogr/embeddings.py never references cloud LLM libraries or credentials
    source = inspect.getsource(embeddings_mod)
    assert "openai" not in source.lower()
    assert "ingest_llm" not in source


def test_build_ingest_llm_func_forwards_openai_compat_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured: list[dict[str, Any]] = []

    class FakeCompletions:
        async def create(
            self, *, model: str, messages: list[dict[str, Any]]
        ) -> SimpleNamespace:
            captured.append({"model": model, "messages": messages})
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content="extracted-graph"))]
            )

    class FakeAsyncOpenAI:
        def __init__(self, *, api_key: str, base_url: str) -> None:
            captured.append({"api_key": api_key, "base_url": base_url})
            self.chat = SimpleNamespace(completions=FakeCompletions())
            self.closed = False

        async def close(self) -> None:
            self.closed = True

    monkeypatch.setattr(rag_index.openai, "AsyncOpenAI", FakeAsyncOpenAI)

    settings = _make_settings(tmp_path)
    llm_func = rag_index.build_ingest_llm_func(settings)
    output = asyncio.run(
        llm_func(
            "Extract entities",
            system_prompt="Be precise",
            history_messages=[{"role": "assistant", "content": "Ready"}],
        )
    )

    assert output == "extracted-graph"
    assert captured[0] == {
        "api_key": "sk-test-secret-12345",
        "base_url": "https://api.example-llm.test/v1",
    }
    assert captured[1]["model"] == "deepseek-chat"
    assert captured[1]["messages"] == [
        {"role": "system", "content": "Be precise"},
        {"role": "assistant", "content": "Ready"},
        {"role": "user", "content": "Extract entities"},
    ]


@pytest.mark.parametrize("stale_status", ["failed", "processing"])
def test_ingest_documents_clears_failed_doc_status_before_retry_insert(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stale_status: str
) -> None:
    settings = _make_settings(tmp_path)
    sources_dir = settings.sources_dir
    sources_dir.mkdir(parents=True, exist_ok=True)
    doc = sources_dir / "aaaa1111bbbb_solar.md"
    doc.write_text(
        "---\nsource_file: solar.md\ndoc_id: aaaa1111bbbb\n---\n\n## Solar\nBody.\n",
        encoding="utf-8",
    )

    events: list[tuple[str, Any]] = []
    status_store: dict[str, dict[str, Any]] = {"aaaa1111bbbb": {"status": stale_status}}

    class FakeDocStatus:
        async def get_by_id(self, doc_id: str) -> dict[str, Any] | None:
            return status_store.get(doc_id)

    class FakeRag:
        doc_status = FakeDocStatus()

        async def initialize_storages(self) -> None:
            return None

        async def finalize_storages(self) -> None:
            return None

        async def adelete_by_doc_id(self, doc_id: str) -> SimpleNamespace:
            events.append(("delete", doc_id))
            status_store.pop(doc_id, None)
            return SimpleNamespace(status="success", message="deleted")

        async def ainsert(self, text: str, *, ids: list[str] | None = None) -> None:
            events.append(("insert", ids))
            if ids:
                status_store[ids[0]] = {"status": "processed"}

    monkeypatch.setattr(rag_index, "build_ingest_lightrag", lambda cfg: FakeRag())
    monkeypatch.setattr(rag_index, "initialize_pipeline_status", None)

    result = asyncio.run(rag_index.ingest_documents([doc], settings=settings))

    assert result.ingested == 1
    assert result.failed == 0
    assert result.deleted == 0
    assert events == [("delete", "aaaa1111bbbb"), ("insert", ["aaaa1111bbbb"])]


def test_ingest_documents_detects_silent_failed_doc_status_after_ainsert(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _make_settings(tmp_path)
    sources_dir = settings.sources_dir
    sources_dir.mkdir(parents=True, exist_ok=True)
    doc = sources_dir / "aaaa1111bbbb_solar.md"
    doc.write_text(
        "---\nsource_file: solar.md\ndoc_id: aaaa1111bbbb\n---\n\n## Solar\nBody.\n",
        encoding="utf-8",
    )

    status_store: dict[str, dict[str, Any]] = {}

    class FakeDocStatus:
        async def get_by_id(self, doc_id: str) -> dict[str, Any] | None:
            return status_store.get(doc_id)

    class FakeRag:
        doc_status = FakeDocStatus()

        async def initialize_storages(self) -> None:
            return None

        async def finalize_storages(self) -> None:
            return None

        async def adelete_by_doc_id(self, doc_id: str) -> SimpleNamespace:
            status_store.pop(doc_id, None)
            return SimpleNamespace(status="success", message="deleted")

        async def ainsert(self, text: str, *, ids: list[str] | None = None) -> None:
            if ids:
                status_store[ids[0]] = {
                    "status": "failed",
                    "error_msg": "Worker execution timeout after 480s Bearer sk-test-secret-12345",
                }

    monkeypatch.setattr(rag_index, "build_ingest_lightrag", lambda cfg: FakeRag())
    monkeypatch.setattr(rag_index, "initialize_pipeline_status", None)

    result = asyncio.run(
        rag_index.ingest_documents(
            [doc],
            settings=settings,
            superseded_doc_ids=["old_doc"],
        )
    )

    assert result.ingested == 0
    assert result.failed == 1
    assert result.deleted == 1
    assert len(result.errors) == 1
    assert "Worker execution timeout after 480s" in result.errors[0]
    assert "sk-test-secret-12345" not in result.errors[0]
    assert "[REDACTED]" in result.errors[0]


def test_ingest_documents_lifecycle_provenance_superseded_and_fault_isolation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    settings = _make_settings(tmp_path, api_key="sk-live-do-not-leak-999")
    sources_dir = settings.sources_dir
    sources_dir.mkdir(parents=True, exist_ok=True)

    doc_one = sources_dir / "aaaa1111bbbb_solar.md"
    doc_one_text = (
        "---\n"
        "source_file: solar.md\n"
        "doc_id: aaaa1111bbbb\n"
        "ingested_at: 2026-12-17T00:00:00Z\n"
        "category: energy\n"
        "---\n\n"
        "## Solar Aspect\nOrient south at 4,000 ft MSL.\n"
    )
    doc_one.write_text(doc_one_text, encoding="utf-8")

    doc_bad = sources_dir / "cccc2222dddd_broken.md"
    doc_bad.write_text(
        "---\nsource_file: broken.md\ndoc_id: cccc2222dddd\n---\n\nBad body.\n",
        encoding="utf-8",
    )

    doc_two = sources_dir / "eeee3333ffff_water.md"
    doc_two_text = (
        "---\n"
        "source_file: water.md\n"
        "doc_id: eeee3333ffff\n"
        "ingested_at: 2026-12-17T00:00:00Z\n"
        "category: water\n"
        "---\n\n"
        "## Filtration\nBoil for 1 minute.\n"
    )
    doc_two.write_text(doc_two_text, encoding="utf-8")

    events: list[tuple[str, Any]] = []

    class FakeRag:
        async def initialize_storages(self) -> None:
            events.append(("init_storages", None))

        async def finalize_storages(self) -> None:
            events.append(("finalize_storages", None))

        async def adelete_by_doc_id(self, doc_id: str) -> None:
            events.append(("delete", doc_id))
            if doc_id == "fail_old_id":
                raise RuntimeError("missing old id")

        async def ainsert(self, text: str, *, ids: list[str] | None = None) -> None:
            events.append(("insert", (ids, text)))
            if ids == ["cccc2222dddd"]:
                raise RuntimeError(
                    "401 Unauthorized Bearer sk-live-do-not-leak-999 api_key=sk-live-do-not-leak-999"
                )

    async def fake_init_pipeline() -> None:
        events.append(("init_pipeline", None))

    monkeypatch.setattr(rag_index, "build_ingest_lightrag", lambda cfg: FakeRag())
    monkeypatch.setattr(rag_index, "initialize_pipeline_status", fake_init_pipeline)

    with caplog.at_level(logging.ERROR):
        result = asyncio.run(
            rag_index.ingest_documents(
                [doc_one, doc_bad, doc_two],
                settings=settings,
                superseded_doc_ids=["old_doc_001", "fail_old_id"],
            )
        )

    assert result.ingested == 2
    assert result.failed == 1
    assert result.deleted == 1
    assert len(result.errors) == 2

    # Lifecycle ordering: init_storages -> init_pipeline -> deletes -> inserts -> finalize_storages
    assert events[0] == ("init_storages", None)
    assert events[1] == ("init_pipeline", None)
    assert events[2] == ("delete", "old_doc_001")
    assert events[3] == ("delete", "fail_old_id")
    assert events[-1] == ("finalize_storages", None)

    inserted = [payload for kind, payload in events if kind == "insert"]
    assert inserted[0] == (["aaaa1111bbbb"], doc_one_text)
    assert inserted[2] == (["eeee3333ffff"], doc_two_text)

    # Zero secret leakage in logs or RagIngestResult.errors
    combined_logs = "\n".join(rec.message for rec in caplog.records) + "\n".join(result.errors)
    assert "sk-live-do-not-leak-999" not in combined_logs
    assert "[REDACTED]" in combined_logs
