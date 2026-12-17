"""Offline unit tests for ogr.rag off-grid LightRAG query engine."""

from __future__ import annotations

import asyncio
import inspect
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

import ingest.rag_index as rag_index
from ingest.fts_index import index_document, init_fts_db
from ingest.parser import NormalizedDocument
from ogr.config import Settings
import ogr.rag as rag_mod


def _make_settings(
    tmp_path: Path,
    *,
    ollama_num_ctx: int = 16384,
    ollama_temp: float = 0.1,
    ollama_keep_alive: str = "5m",
    query_llm_model: str = "qwen3:8b",
) -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        inbox_dir=tmp_path / "inbox",
        ollama_host="http://127.0.0.1:11434",
        embed_model="nomic-embed-text",
        query_llm_model=query_llm_model,
        ollama_num_ctx=ollama_num_ctx,
        ollama_temp=ollama_temp,
        ollama_keep_alive=ollama_keep_alive,
        ingest_llm_base_url="https://api.example-llm.test/v1",
        ingest_llm_api_key="sk-should-never-be-read-off-grid",
        ingest_llm_model="deepseek-chat",
        rclone_remote="remote:ogr-data",
    )


@pytest.mark.parametrize(
    ("num_ctx", "temp", "keep_alive", "model"),
    [
        (16384, 0.1, "5m", "qwen3:8b"),
        (32768, 0.0, "0", "llama3.1:8b"),
    ],
)
def test_build_query_llm_func_forwards_ollama_options_and_top_level_keep_alive(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    num_ctx: int,
    temp: float,
    keep_alive: str,
    model: str,
) -> None:
    calls: list[dict[str, Any]] = []

    class FakeOllamaAsyncClient:
        def __init__(self, host: str) -> None:
            self.host = host

        async def chat(
            self,
            *,
            model: str,
            messages: list[dict[str, Any]],
            options: dict[str, Any],
            keep_alive: str | float | None = None,
            **extras: Any,
        ) -> SimpleNamespace:
            calls.append(
                {
                    "host": self.host,
                    "model": model,
                    "messages": messages,
                    "options": options,
                    "keep_alive": keep_alive,
                    "extras": extras,
                }
            )
            return SimpleNamespace(message=SimpleNamespace(content="BLUF answer."))

    monkeypatch.setattr(rag_mod.ollama, "AsyncClient", FakeOllamaAsyncClient)

    settings = _make_settings(
        tmp_path,
        ollama_num_ctx=num_ctx,
        ollama_temp=temp,
        ollama_keep_alive=keep_alive,
        query_llm_model=model,
    )
    llm_func = rag_mod.build_query_llm_func(settings)
    result = asyncio.run(llm_func("What solar aspect?", system_prompt="Be concise."))

    assert result == "BLUF answer."
    assert len(calls) == 1
    assert calls[0]["host"] == "http://127.0.0.1:11434"
    assert calls[0]["model"] == model
    assert calls[0]["options"] == {"num_ctx": num_ctx, "temperature": temp}
    assert "keep_alive" not in calls[0]["options"]
    assert calls[0]["keep_alive"] == keep_alive
    if model.startswith("qwen3"):
        assert calls[0]["extras"] == {"think": False}
    else:
        assert calls[0]["extras"] == {}


def test_build_query_llm_func_forwards_json_response_format_and_disables_thinking(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[dict[str, Any]] = []

    class FakeOllamaAsyncClient:
        def __init__(self, host: str) -> None:
            self.host = host

        async def chat(
            self,
            *,
            model: str,
            messages: list[dict[str, Any]],
            options: dict[str, Any],
            keep_alive: str | float | None = None,
            **extras: Any,
        ) -> SimpleNamespace:
            calls.append({"messages": messages, "options": options, "extras": extras})
            return SimpleNamespace(message=SimpleNamespace(content='{"keywords": []}'))

    monkeypatch.setattr(rag_mod.ollama, "AsyncClient", FakeOllamaAsyncClient)
    settings = _make_settings(tmp_path, query_llm_model="qwen3:8b")
    llm_func = rag_mod.build_query_llm_func(settings)
    result = asyncio.run(
        llm_func("Extract keywords", response_format={"type": "json_object"})
    )

    assert result == '{"keywords": []}'
    assert len(calls) == 1
    assert calls[0]["extras"] == {"format": "json", "think": False}
    assert calls[0]["options"] == {"num_ctx": 16384, "temperature": 0.1}


def test_embedding_parity_between_ingest_and_query(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    ingest_rag = rag_index.build_ingest_lightrag(settings)
    query_rag = rag_mod.build_query_lightrag(settings)

    assert ingest_rag.embedding_func.embedding_dim == 768
    assert query_rag.embedding_func.embedding_dim == 768
    assert ingest_rag.embedding_func.max_token_size == 8192
    assert query_rag.embedding_func.max_token_size == 8192
    assert ingest_rag.embedding_func.model_name == query_rag.embedding_func.model_name == "nomic-embed-text"


@pytest.mark.parametrize("mode", ["local", "global", "hybrid", "naive"])
def test_query_rag_supports_all_valid_modes_and_lifecycle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    settings = _make_settings(tmp_path)
    settings.lightrag_store_dir.mkdir(parents=True, exist_ok=True)
    (settings.lightrag_store_dir / "kv_store_doc_status.json").write_text("{}", encoding="utf-8")

    events: list[tuple[str, Any]] = []

    class FakeRag:
        async def initialize_storages(self) -> None:
            events.append(("init_storages", None))

        async def finalize_storages(self) -> None:
            events.append(("finalize_storages", None))

        async def aquery(self, question: str, *, param: Any) -> str:
            events.append(("aquery", (question, param.mode, param.user_prompt)))
            return f"Answer in {param.mode}"

    async def fake_init_pipeline() -> None:
        events.append(("init_pipeline", None))

    monkeypatch.setattr(rag_mod, "build_query_lightrag", lambda cfg: FakeRag())
    monkeypatch.setattr(rag_mod, "initialize_pipeline_status", fake_init_pipeline)

    answer = rag_mod.query_rag("Solar aspect?", mode=mode, settings=settings)
    assert answer == f"Answer in {mode}"
    assert events[0] == ("init_storages", None)
    assert events[1] == ("init_pipeline", None)
    assert events[2][0] == "aquery"
    assert events[2][1][1] == mode
    assert events[-1] == ("finalize_storages", None)


def test_query_rag_with_fts_injects_top_3_hits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _make_settings(tmp_path)
    settings.lightrag_store_dir.mkdir(parents=True, exist_ok=True)
    (settings.lightrag_store_dir / "graph.graphml").write_text("<graphml/>", encoding="utf-8")

    conn = init_fts_db(settings.fts_db_path)
    try:
        for idx in range(1, 5):
            doc = NormalizedDocument(
                doc_id=f"doc{idx}",
                sha256=f"sha{idx}",
                source_file=f"solar_{idx}.md",
                category="energy",
                ingested_at="2026-12-17T00:00:00Z",
                normalized_path=tmp_path / f"doc{idx}.md",
                body=f"## Solar {idx}\nOrient solar panels due south at 4,000 ft MSL.",
                full_markdown=f"## Solar {idx}\nOrient solar panels due south at 4,000 ft MSL.",
            )
            index_document(conn, doc)
    finally:
        conn.close()

    captured_prompts: list[str] = []

    class FakeRag:
        async def initialize_storages(self) -> None:
            return None

        async def finalize_storages(self) -> None:
            return None

        async def aquery(self, question: str, *, param: Any) -> str:
            captured_prompts.append(param.user_prompt or "")
            return "BLUF with FTS."

    monkeypatch.setattr(rag_mod, "build_query_lightrag", lambda cfg: FakeRag())
    monkeypatch.setattr(rag_mod, "initialize_pipeline_status", None)

    answer = rag_mod.query_rag("solar south", with_fts=True, settings=settings)
    assert answer == "BLUF with FTS."
    assert len(captured_prompts) == 1
    assert "<verbatim_fts5_reference_context>" in captured_prompts[0]
    assert captured_prompts[0].count("source_file=") == 3


def test_query_rag_error_handling_and_finalize_on_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _make_settings(tmp_path)

    with pytest.raises(rag_mod.InvalidQueryModeError, match="Unsupported|Supported modes"):
        rag_mod.query_rag("Solar?", mode="invalid_mode", settings=settings)

    with pytest.raises(rag_mod.RagStoreNotInitializedError, match="LightRAG store is not initialized"):
        rag_mod.query_rag("Solar?", settings=settings)

    # Now create store file and test Ollama connection error + finalize_storages cleanup
    settings.lightrag_store_dir.mkdir(parents=True, exist_ok=True)
    (settings.lightrag_store_dir / "vdb.json").write_text("{}", encoding="utf-8")

    finalized = False

    class FailingRag:
        async def initialize_storages(self) -> None:
            return None

        async def finalize_storages(self) -> None:
            nonlocal finalized
            finalized = True

        async def aquery(self, question: str, *, param: Any) -> str:
            raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(rag_mod, "build_query_lightrag", lambda cfg: FailingRag())
    monkeypatch.setattr(rag_mod, "initialize_pipeline_status", None)

    with pytest.raises(rag_mod.OllamaConnectionError, match="ollama serve"):
        rag_mod.query_rag("Solar?", settings=settings)
    assert finalized is True


def test_ogr_rag_strict_off_grid_isolation() -> None:
    source = inspect.getsource(rag_mod)
    assert "ingest_llm_api_key" not in source
    assert "ingest_llm_base_url" not in source
    assert "openai" not in source.lower()
    assert "from ingest" not in source
    assert "import ingest" not in source


def _make_initialized_store(settings: Settings) -> None:
    settings.lightrag_store_dir.mkdir(parents=True, exist_ok=True)
    (settings.lightrag_store_dir / "kv_store_doc_status.json").write_text(
        "{}", encoding="utf-8"
    )


def test_normalize_conversation_history_validates_copies_and_truncates() -> None:
    assert rag_mod.MAX_HISTORY_TURN_PAIRS == 6
    assert rag_mod.normalize_conversation_history(None) == []
    assert rag_mod.normalize_conversation_history([]) == []

    source_msgs = [
        {"role": " USER ", "content": "First question"},
        {"role": "Assistant", "content": "First answer"},
    ]
    normalized = rag_mod.normalize_conversation_history(source_msgs)
    assert normalized == [
        {"role": "user", "content": "First question"},
        {"role": "assistant", "content": "First answer"},
    ]
    # Defensive copy: mutating normalized output or input does not alias.
    normalized[0]["content"] = "mutated"
    assert source_msgs[0]["content"] == "First question"

    # 8 turn pairs (16 messages) -> last 6 turn pairs (12 messages, indices 4..15)
    long_history = [
        {"role": "user" if i % 2 == 0 else "assistant", "content": f"msg-{i}"}
        for i in range(16)
    ]
    bounded = rag_mod.normalize_conversation_history(long_history)
    assert len(bounded) == 12
    assert [m["content"] for m in bounded] == [f"msg-{i}" for i in range(4, 16)]

    # Custom max_turn_pairs=0 returns empty list after validation
    assert rag_mod.normalize_conversation_history(source_msgs, max_turn_pairs=0) == []

    with pytest.raises(ValueError, match="max_turn_pairs"):
        rag_mod.normalize_conversation_history(source_msgs, max_turn_pairs=-1)

    with pytest.raises(ValueError, match="role"):
        rag_mod.normalize_conversation_history([{"role": "system", "content": "hi"}])

    with pytest.raises(ValueError, match="content"):
        rag_mod.normalize_conversation_history([{"role": "user", "content": 123}])  # type: ignore[list-item]

    with pytest.raises(ValueError, match="mapping"):
        rag_mod.normalize_conversation_history(["not-a-mapping"])  # type: ignore[list-item]


def test_query_rag_forwards_bounded_conversation_history_and_preserves_stateless_parity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _make_settings(tmp_path)
    _make_initialized_store(settings)

    captured_params: list[Any] = []

    class FakeRag:
        async def initialize_storages(self) -> None:
            return None

        async def finalize_storages(self) -> None:
            return None

        async def aquery(self, question: str, *, param: Any) -> str:
            captured_params.append(param)
            return "BLUF multi-turn answer."

    monkeypatch.setattr(rag_mod, "build_query_lightrag", lambda cfg: FakeRag())
    monkeypatch.setattr(rag_mod, "initialize_pipeline_status", None)

    # 1. Stateless None and [] match default QueryParam
    rag_mod.query_rag("Solar?", mode="hybrid", settings=settings)
    rag_mod.query_rag("Solar?", mode="hybrid", conversation_history=None, settings=settings)
    rag_mod.query_rag("Solar?", mode="hybrid", conversation_history=[], settings=settings)

    base_param = rag_mod.QueryParam(mode="hybrid", user_prompt=captured_params[0].user_prompt)
    for param in captured_params:
        assert param == base_param
        assert param.conversation_history == []

    # 2. Two-message forwarding
    two_msgs = [
        {"role": "user", "content": "What is R-19?"},
        {"role": "assistant", "content": "Fiberglass batt insulation."},
    ]
    rag_mod.query_rag(
        "Where is it installed?",
        mode="hybrid",
        conversation_history=two_msgs,
        settings=settings,
    )
    assert captured_params[-1].conversation_history == two_msgs

    # 3. 8 turn pairs (16 messages) truncated to most recent 12 messages
    eight_pairs = [
        {"role": "user" if i % 2 == 0 else "assistant", "content": f"turn-{i}"}
        for i in range(16)
    ]
    rag_mod.query_rag(
        "Follow-up?",
        mode="local",
        conversation_history=eight_pairs,
        settings=settings,
    )
    forwarded = captured_params[-1].conversation_history
    assert len(forwarded) == 12
    assert [m["content"] for m in forwarded] == [f"turn-{i}" for i in range(4, 16)]

    # 4. Invalid role or non-string content raises ValueError before LightRAG query
    with pytest.raises(ValueError, match="role"):
        rag_mod.query_rag(
            "Follow-up?",
            conversation_history=[{"role": "tool", "content": "x"}],
            settings=settings,
        )
    with pytest.raises(ValueError, match="content"):
        rag_mod.query_rag(
            "Follow-up?",
            conversation_history=[{"role": "user", "content": None}],  # type: ignore[list-item]
            settings=settings,
        )
