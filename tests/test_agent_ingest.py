"""Offline tests for ingest.agent_ingest (agent-driven LightRAG custom KG bridge)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from typing import Any

from lightrag import LightRAG, QueryParam
from lightrag.kg.shared_storage import initialize_pipeline_status
from lightrag.utils import EmbeddingFunc
import numpy as np
import pytest

import ingest.agent_ingest as agent_ingest
from ogr.config import Settings
import ogr.embeddings as embeddings_mod
from ogr.fts import search_fts


def _make_settings(tmp_path: Path) -> Settings:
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
        ingest_llm_api_key="",
        ingest_llm_model="deepseek-chat",
        rclone_remote="remote:ogr-data",
    )


def _mock_ollama_embeddings(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    embed_calls: list[list[str]] = []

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
            embed_calls.append(list(input))
            vectors = []
            for _ in input:
                vec = [0.0] * 768
                vec[0] = 1.0
                vectors.append(vec)
            return SimpleNamespace(embeddings=vectors)

    monkeypatch.setattr(embeddings_mod.ollama, "AsyncClient", FakeOllamaAsyncClient)
    return embed_calls


def test_agent_ingest_end_to_end_with_real_lightrag_and_query(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    embed_calls = _mock_ollama_embeddings(monkeypatch)
    settings = _make_settings(tmp_path)
    (settings.inbox_dir / "construction").mkdir(parents=True)
    cabin = settings.inbox_dir / "construction" / "cabin.md"
    cabin.write_text(
        "## Wall Insulation\nUse R-19 fiberglass batts in 2x6 exterior wall cavities.\n",
        encoding="utf-8",
    )

    first = agent_ingest.prepare_next_batch(settings)
    assert first.status == "pending"
    assert first.batch_index == 0
    assert first.total_batches == 1
    assert first.chunk_ids == ("c0",)
    assert first.pending_path is not None and first.pending_path.is_file()
    assert first.extracted_path is not None

    pending_payload = json.loads(first.pending_path.read_text(encoding="utf-8"))
    assert pending_payload["file_path"] == "construction/cabin.md"
    assert "[cabin.md | Wall Insulation | construction]" in pending_payload["chunks"][0]["content"]

    extracted_payload = {
        "doc_id": first.doc_id,
        "batch_index": 0,
        "entities": [
            {
                "entity_name": "R-19 Fiberglass Batts",
                "entity_type": "material",
                "description": "Insulation rated R-19 for 2x6 exterior walls.",
                "source_id": "c0",
            },
            {
                "entity_name": "2x6 Wall Cavity",
                "entity_type": "structure",
                "description": "Standard 2x6 exterior framing cavity.",
                "source_id": "c0",
            },
        ],
        "relationships": [
            {
                "src_id": "R-19 Fiberglass Batts",
                "tgt_id": "2x6 Wall Cavity",
                "description": "R-19 fiberglass batts are installed inside 2x6 wall cavities.",
                "keywords": "insulation, framing",
                "weight": 1.0,
                "source_id": "c0",
            }
        ],
    }
    first.extracted_path.write_text(json.dumps(extracted_payload), encoding="utf-8")

    commit_res = asyncio.run(agent_ingest.acommit_batch(first.extracted_path, settings=settings))
    assert commit_res.ok is True
    assert commit_res.doc_complete is True
    assert commit_res.chunks == 1
    assert commit_res.entities == 2
    assert commit_res.relationships == 1
    assert len(embed_calls) >= 1
    assert not first.pending_path.exists()
    assert not first.extracted_path.exists()
    assert (settings.lightrag_store_dir / "graph_chunk_entity_relation.graphml").is_file()

    done = agent_ingest.prepare_next_batch(settings)
    assert done.status == "done"
    assert done.total_docs == 1

    # Verify both FTS5 and LightRAG hybrid query can retrieve from the committed store
    fts_hits = search_fts(settings.fts_db_path, "R-19")
    assert len(fts_hits) == 1
    assert fts_hits[0].source_file == "cabin.md"

    async def _query_hybrid() -> str:
        async def fake_query_llm(
            prompt: str, system_prompt: str | None = None, **kwargs: Any
        ) -> str:
            if "high_level_keywords" in (system_prompt or "") or "high_level_keywords" in prompt:
                return '{"high_level_keywords": ["insulation"], "low_level_keywords": ["R-19"]}'
            return "BLUF: Use R-19 fiberglass batts in 2x6 walls [cabin.md]."

        rag = LightRAG(
            working_dir=str(settings.lightrag_store_dir),
            llm_model_func=fake_query_llm,
            llm_model_name="fake-query",
            embedding_func=embeddings_mod.build_local_embedding_func(settings),
        )
        await rag.initialize_storages()
        await initialize_pipeline_status()
        try:
            return await rag.aquery(
                "What insulation should be used in 2x6 walls?",
                param=QueryParam(mode="hybrid"),
            )
        finally:
            await rag.finalize_storages()

    answer = asyncio.run(_query_hybrid())
    assert "R-19" in answer


def test_agent_ingest_multi_batch_resumability(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _mock_ollama_embeddings(monkeypatch)
    settings = _make_settings(tmp_path)
    settings.inbox_dir.mkdir(parents=True)
    sections = "\n\n".join(
        f"## Section {i}\nFact {i} about off-grid water filtration step {i}."
        for i in range(5)
    )
    (settings.inbox_dir / "water.md").write_text(sections, encoding="utf-8")

    for expected_batch in range(3):
        nxt = agent_ingest.prepare_next_batch(settings, batch_size=2)
        assert nxt.status == "pending"
        assert nxt.batch_index == expected_batch
        assert nxt.total_batches == 3
        assert nxt.extracted_path is not None

        payload = {
            "doc_id": nxt.doc_id,
            "batch_index": expected_batch,
            "entities": [
                {
                    "entity_name": f"Filter Stage {expected_batch}",
                    "entity_type": "equipment",
                    "description": f"Water filtration stage {expected_batch}.",
                    "source_id": nxt.chunk_ids[0],
                }
            ],
            "relationships": [],
        }
        nxt.extracted_path.write_text(json.dumps(payload), encoding="utf-8")
        res = asyncio.run(
        agent_ingest.acommit_batch(
            nxt.extracted_path,
            settings=settings,
            pending_path=nxt.pending_path,
        )
    )
        assert res.ok is True
        assert res.doc_complete is (expected_batch == 2)

        status_summary = agent_ingest.get_ingest_status(settings)
        if expected_batch < 2:
            assert status_summary.in_progress == 1
            assert status_summary.agent_completed == 0
        else:
            assert status_summary.in_progress == 0
            assert status_summary.agent_completed == 1

    final = agent_ingest.prepare_next_batch(settings, batch_size=2)
    assert final.status == "done"


@pytest.mark.parametrize(
    ("mutator", "expected_substr"),
    [
        (lambda d: d.update({"doc_id": "wrong_id"}), "doc_id"),
        (
            lambda d: d["entities"][0].update({"source_id": "c99"}),
            "invalid",
        ),
        (
            lambda d: d["relationships"].append(
                {
                    "src_id": "Solar Panel",
                    "tgt_id": "  solar   panel ",
                    "description": "Self loop",
                    "keywords": "solar",
                    "weight": 1.0,
                    "source_id": "c0",
                }
            ),
            "self-loop",
        ),
        (
            lambda d: d["relationships"].append(
                {
                    "src_id": "Solar Panel",
                    "tgt_id": "Battery",
                    "description": "Charges battery",
                    "keywords": "solar, battery",
                    "weight": 0.5,
                    "source_id": "c0",
                }
            ),
            "weight",
        ),
        (
            lambda d: d["relationships"].append(
                {
                    "src_id": "Solar Panel",
                    "tgt_id": "Battery",
                    "description": "Charges battery",
                    "keywords": "solar, battery",
                    "weight": True,
                    "source_id": "c0",
                }
            ),
            "weight",
        ),
        (
            lambda d: d["entities"][0].update({"description": "   "}),
            "description",
        ),
    ],
)
def test_agent_ingest_validation_rejects_bad_payloads_without_touching_lightrag(
    tmp_path: Path, mutator: Any, expected_substr: str
) -> None:
    settings = _make_settings(tmp_path)
    settings.inbox_dir.mkdir(parents=True)
    (settings.inbox_dir / "solar.md").write_text(
        "## Solar\nConnect Solar Panel to Battery.\n", encoding="utf-8"
    )

    nxt = agent_ingest.prepare_next_batch(settings)
    assert nxt.status == "pending"
    assert nxt.pending_path is not None and nxt.extracted_path is not None

    payload: dict[str, Any] = {
        "doc_id": nxt.doc_id,
        "batch_index": 0,
        "entities": [
            {
                "entity_name": "Solar Panel",
                "entity_type": "equipment",
                "description": "PV module.",
                "source_id": "c0",
            }
        ],
        "relationships": [],
    }
    mutator(payload)
    nxt.extracted_path.write_text(json.dumps(payload), encoding="utf-8")

    res = asyncio.run(
        agent_ingest.acommit_batch(
            nxt.extracted_path,
            settings=settings,
            pending_path=nxt.pending_path,
        )
    )
    assert res.ok is False
    assert any(expected_substr.lower() in err.lower() for err in res.errors)
    assert not settings.lightrag_store_dir.exists()
    assert nxt.pending_path.is_file()
    assert nxt.extracted_path.is_file()


def test_agent_ingest_validation_rejects_invalid_json_file(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    bad_file = tmp_path / "bad.json"
    bad_file.write_text("{not valid json", encoding="utf-8")

    res = asyncio.run(agent_ingest.acommit_batch(bad_file, settings=settings))
    assert res.ok is False
    assert "Invalid JSON" in res.errors[0]


def test_agent_ingest_deduplicates_entities_and_relationships_within_batch() -> None:
    pending = {
        "doc_id": "abc123def456",
        "batch_index": 0,
        "file_path": "energy/solar.md",
        "chunks": [{"source_id": "c0", "chunk_order_index": 0, "content": "text"}],
    }
    extracted = {
        "doc_id": "abc123def456",
        "batch_index": 0,
        "entities": [
            {
                "entity_name": "Solar Panel",
                "entity_type": "equipment",
                "description": "Generates DC power.",
                "source_id": "c0",
            },
            {
                "entity_name": "solar panel",
                "entity_type": "equipment",
                "description": "Mounted facing south.",
                "source_id": "c0",
            },
        ],
        "relationships": [
            {
                "src_id": "Solar Panel",
                "tgt_id": "Charge Controller",
                "description": "Feeds MPPT input.",
                "keywords": "solar, mppt",
                "weight": 1.0,
                "source_id": "c0",
            },
            {
                "src_id": "Charge Controller",
                "tgt_id": "solar panel",
                "description": "Regulates charging current.",
                "keywords": "mppt, regulation",
                "weight": 2.0,
                "source_id": "c0",
            },
        ],
    }

    custom_kg, errors = agent_ingest.validate_and_build_custom_kg(extracted, pending)
    assert errors == []
    assert custom_kg is not None
    assert len(custom_kg["entities"]) == 1
    assert "Generates DC power." in custom_kg["entities"][0]["description"]
    assert "Mounted facing south." in custom_kg["entities"][0]["description"]
    assert len(custom_kg["relationships"]) == 1
    rel = custom_kg["relationships"][0]
    assert rel["weight"] == 2.0
    assert rel["keywords"] == "solar, mppt, regulation"


def test_agent_ingest_skips_cloud_processed_and_handles_updates_and_store_wipe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _mock_ollama_embeddings(monkeypatch)
    settings = _make_settings(tmp_path)
    settings.inbox_dir.mkdir(parents=True)
    doc = settings.inbox_dir / "guide.md"
    doc.write_text("## Intro\nVersion 1.\n", encoding="utf-8")

    # First, simulate cloud LightRAG already having processed this doc_id
    first_scan = agent_ingest.prepare_next_batch(settings)
    assert first_scan.status == "pending"
    first_doc_id = first_scan.doc_id
    settings.lightrag_store_dir.mkdir(parents=True, exist_ok=True)
    (settings.lightrag_store_dir / "kv_store_doc_status.json").write_text(
        json.dumps({first_doc_id: {"status": "processed"}}),
        encoding="utf-8",
    )

    skipped = agent_ingest.prepare_next_batch(settings)
    assert skipped.status == "done"

    # Update the file -> new doc_id must be queued, old state cleaned
    doc.write_text("## Intro\nVersion 2.\n", encoding="utf-8")
    nxt = agent_ingest.prepare_next_batch(settings)
    assert nxt.status == "pending"
    assert nxt.doc_id != first_doc_id
    assert nxt.extracted_path is not None

    nxt.extracted_path.write_text(
        json.dumps(
            {
                "doc_id": nxt.doc_id,
                "batch_index": 0,
                "entities": [],
                "relationships": [],
            }
        ),
        encoding="utf-8",
    )
    res = asyncio.run(
        agent_ingest.acommit_batch(
            nxt.extracted_path,
            settings=settings,
            pending_path=nxt.pending_path,
        )
    )
    assert res.ok is True
    assert agent_ingest.prepare_next_batch(settings).status == "done"

    # Wipe lightrag_store -> previously completed doc must be re-queued
    for item in settings.lightrag_store_dir.iterdir():
        if item.is_file():
            item.unlink()
    requeued = agent_ingest.prepare_next_batch(settings)
    assert requeued.status == "pending"
    assert requeued.doc_id == nxt.doc_id


def test_agent_ingest_empty_doc_and_chunks_only_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _mock_ollama_embeddings(monkeypatch)
    settings = _make_settings(tmp_path)
    settings.inbox_dir.mkdir(parents=True)
    (settings.inbox_dir / "empty.txt").write_text("   \n", encoding="utf-8")
    (settings.inbox_dir / "notes.txt").write_text("Just plain text notes.", encoding="utf-8")

    nxt = agent_ingest.prepare_next_batch(settings)
    assert nxt.status == "pending"
    assert nxt.source_file == "notes.txt"
    assert nxt.extracted_path is not None

    nxt.extracted_path.write_text(
        json.dumps(
            {
                "doc_id": nxt.doc_id,
                "batch_index": 0,
                "entities": [],
                "relationships": [],
            }
        ),
        encoding="utf-8",
    )
    res = asyncio.run(
        agent_ingest.acommit_batch(
            nxt.extracted_path,
            settings=settings,
            pending_path=nxt.pending_path,
        )
    )
    assert res.ok is True
    assert res.chunks == 1
    assert res.entities == 0
    assert res.relationships == 0
    assert agent_ingest.prepare_next_batch(settings).status == "done"


def test_agent_ingest_commit_ollama_unreachable_preserves_state(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("OGR_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OGR_INBOX_DIR", str(tmp_path / "inbox"))
    monkeypatch.setenv("OLLAMA_HOST", "http://127.0.0.1:1")
    monkeypatch.chdir(tmp_path)

    (tmp_path / "inbox").mkdir(parents=True)
    (tmp_path / "inbox" / "first_aid.md").write_text(
        "## Burns\nCool with clean water.\n", encoding="utf-8"
    )

    assert agent_ingest.main(["next"]) == 0
    next_out = capsys.readouterr().out
    assert "STATUS: PENDING" in next_out

    pending_dir = tmp_path / "data" / "agent_ingest" / "pending"
    pending_file = next(pending_dir.glob("*.json"))
    pending_data = json.loads(pending_file.read_text(encoding="utf-8"))

    extracted_file = tmp_path / "data" / "agent_ingest" / "extracted" / pending_file.name
    extracted_file.write_text(
        json.dumps(
            {
                "doc_id": pending_data["doc_id"],
                "batch_index": 0,
                "entities": [],
                "relationships": [],
            }
        ),
        encoding="utf-8",
    )

    exit_code = agent_ingest.main(["commit", str(extracted_file)])
    err_out = capsys.readouterr().err
    assert exit_code == 1
    assert "Ollama" in err_out
    assert "Traceback" not in err_out
    assert pending_file.is_file()
    assert extracted_file.is_file()


def test_agent_ingest_cli_status_and_help(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    proc = subprocess.run(
        [sys.executable, "-m", "ingest.agent_ingest", "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert "next" in proc.stdout
    assert "commit" in proc.stdout
    assert "status" in proc.stdout

    monkeypatch.setenv("OGR_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OGR_INBOX_DIR", str(tmp_path / "inbox"))
    monkeypatch.chdir(tmp_path)
    assert agent_ingest.main(["status"]) == 0
    out = capsys.readouterr().out
    assert "total_docs=0" in out
