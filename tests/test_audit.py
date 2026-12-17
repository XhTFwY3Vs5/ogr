"""Offline unit tests for ingest.audit (read-only ingest quality & parity auditor)."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

import ingest.audit as audit
from ingest.fts_index import index_document, init_fts_db
from ingest.parser import NormalizedDocument
from ogr.config import Settings
import ogr.embeddings as embeddings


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


def _write_graphml(
    path: Path,
    nodes: list[dict[str, str]],
    edges: list[dict[str, str]],
) -> None:
    lines = [
        '<?xml version="1.0" encoding="utf-8"?>',
        '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">',
        '  <key id="d0" for="node" attr.name="entity_id" attr.type="string"/>',
        '  <key id="d1" for="node" attr.name="entity_type" attr.type="string"/>',
        '  <key id="d2" for="node" attr.name="description" attr.type="string"/>',
        '  <key id="d3" for="node" attr.name="source_id" attr.type="string"/>',
        '  <key id="d4" for="node" attr.name="file_path" attr.type="string"/>',
        '  <key id="d6" for="edge" attr.name="weight" attr.type="double"/>',
        '  <key id="d7" for="edge" attr.name="description" attr.type="string"/>',
        '  <key id="d8" for="edge" attr.name="keywords" attr.type="string"/>',
        '  <key id="d9" for="edge" attr.name="source_id" attr.type="string"/>',
        '  <key id="d10" for="edge" attr.name="file_path" attr.type="string"/>',
        '  <graph edgedefault="undirected">',
    ]
    for n in nodes:
        lines.append(f'    <node id="{n["id"]}">')
        lines.append(f'      <data key="d0">{n.get("entity_id", n["id"])}</data>')
        lines.append(f'      <data key="d1">{n.get("entity_type", "concept")}</data>')
        lines.append(f'      <data key="d2">{n.get("description", "")}</data>')
        lines.append(f'      <data key="d3">{n.get("source_id", "")}</data>')
        lines.append(f'      <data key="d4">{n.get("file_path", "doc.md")}</data>')
        lines.append("    </node>")
    for e in edges:
        lines.append(f'    <edge source="{e["source"]}" target="{e["target"]}">')
        lines.append(f'      <data key="d6">{e.get("weight", "1.0")}</data>')
        lines.append(f'      <data key="d7">{e.get("description", "")}</data>')
        lines.append(f'      <data key="d8">{e.get("keywords", "")}</data>')
        lines.append(f'      <data key="d9">{e.get("source_id", "")}</data>')
        lines.append(f'      <data key="d10">{e.get("file_path", "doc.md")}</data>')
        lines.append("    </edge>")
    lines.append("  </graph>")
    lines.append("</graphml>")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _build_healthy_corpus(settings: Settings, doc_id: str = "abc123def456") -> None:
    settings.sources_dir.mkdir(parents=True, exist_ok=True)
    settings.lightrag_store_dir.mkdir(parents=True, exist_ok=True)
    (settings.data_dir / "agent_ingest").mkdir(parents=True, exist_ok=True)

    body_text = (
        "# Cabin Guide\n"
        "Reference guide for off-grid cabin framing and electrical wiring standards.\n\n"
        "## Wall Framing\n"
        "Use 2x6 studs spaced 16 in on center with R-19 fiberglass batts.\n\n"
        "| Component | Spec |\n"
        "| --- | --- |\n"
        "| Studs | 2x6 at 16 in |\n"
        "| Insulation | R-19 |\n\n"
        "## Electrical Wiring\n"
        "Run 12 AWG copper wire on 20 A branch circuits with grounded outlets.\n"
    )
    md_text = (
        "---\n"
        "source_file: guide.md\n"
        f"doc_id: {doc_id}\n"
        'ingested_at: "2026-12-17T12:00:00Z"\n'
        "category: construction\n"
        "---\n\n"
        + body_text
    )
    norm_path = settings.sources_dir / f"{doc_id}_guide.md"
    norm_path.write_text(md_text, encoding="utf-8")
    norm_doc = NormalizedDocument(
        doc_id=doc_id,
        sha256="a" * 64,
        source_file="guide.md",
        category="construction",
        ingested_at="2026-12-17T12:00:00Z",
        normalized_path=norm_path,
        body=body_text,
        full_markdown=md_text,
    )
    conn = init_fts_db(settings.fts_db_path)
    try:
        index_document(conn, norm_doc)
    finally:
        conn.close()

    c1 = "chunk-11111111"
    c2 = "chunk-22222222"
    (settings.lightrag_store_dir / "kv_store_text_chunks.json").write_text(
        json.dumps(
            {
                c1: {
                    "tokens": 25,
                    "content": "Use 2x6 studs spaced 16 in on center with R-19 fiberglass batts.",
                    "chunk_order_index": 0,
                    "full_doc_id": doc_id,
                    "file_path": "guide.md",
                },
                c2: {
                    "tokens": 18,
                    "content": "Run 12 AWG copper wire on 20 A branch circuits.",
                    "chunk_order_index": 1,
                    "full_doc_id": doc_id,
                    "file_path": "guide.md",
                },
            }
        ),
        encoding="utf-8",
    )
    (settings.lightrag_store_dir / "vdb_chunks.json").write_text(
        json.dumps(
            {
                "embedding_dim": 768,
                "data": [
                    {"__id__": c1, "full_doc_id": doc_id, "file_path": "guide.md"},
                    {"__id__": c2, "full_doc_id": doc_id, "file_path": "guide.md"},
                ],
            }
        ),
        encoding="utf-8",
    )
    (settings.lightrag_store_dir / "vdb_entities.json").write_text(
        json.dumps(
            {
                "embedding_dim": 768,
                "data": [
                    {"__id__": "ent-1", "entity_name": "R-19 Fiberglass Batts"},
                    {"__id__": "ent-2", "entity_name": "2x6 Studs"},
                    {"__id__": "ent-3", "entity_name": "12 AWG Copper Wire"},
                ],
            }
        ),
        encoding="utf-8",
    )
    (settings.lightrag_store_dir / "vdb_relationships.json").write_text(
        json.dumps(
            {
                "embedding_dim": 768,
                "data": [
                    {"__id__": "rel-1", "src_id": "R-19 Fiberglass Batts", "tgt_id": "2x6 Studs"},
                    {"__id__": "rel-2", "src_id": "2x6 Studs", "tgt_id": "12 AWG Copper Wire"},
                ],
            }
        ),
        encoding="utf-8",
    )
    (settings.lightrag_store_dir / "kv_store_entity_chunks.json").write_text(
        json.dumps(
            {
                "R-19 Fiberglass Batts": {"chunk_ids": [c1]},
                "2x6 Studs": {"chunk_ids": [c1]},
                "12 AWG Copper Wire": {"chunk_ids": [c2]},
            }
        ),
        encoding="utf-8",
    )
    (settings.lightrag_store_dir / "kv_store_relation_chunks.json").write_text(
        json.dumps(
            {
                "R-19 Fiberglass Batts<SEP>2x6 Studs": {"chunk_ids": [c1]},
                "2x6 Studs<SEP>12 AWG Copper Wire": {"chunk_ids": [c2]},
            }
        ),
        encoding="utf-8",
    )
    _write_graphml(
        settings.lightrag_store_dir / "graph_chunk_entity_relation.graphml",
        nodes=[
            {
                "id": "R-19 Fiberglass Batts",
                "entity_type": "material",
                "description": "Wall cavity insulation rated at R-19.",
                "source_id": c1,
                "file_path": "guide.md",
            },
            {
                "id": "2x6 Studs",
                "entity_type": "material",
                "description": "Framing studs spaced 16 in on center.",
                "source_id": c1,
                "file_path": "guide.md",
            },
            {
                "id": "12 AWG Copper Wire",
                "entity_type": "material",
                "description": "Conductor for 20 A branch circuits.",
                "source_id": c2,
                "file_path": "guide.md",
            },
        ],
        edges=[
            {
                "source": "R-19 Fiberglass Batts",
                "target": "2x6 Studs",
                "weight": "1.0",
                "description": "R-19 batts fit between 2x6 studs.",
                "keywords": "insulation, framing",
                "source_id": c1,
                "file_path": "guide.md",
            },
            {
                "source": "2x6 Studs",
                "target": "12 AWG Copper Wire",
                "weight": "1.0",
                "description": "12 AWG copper wire is routed through 2x6 studs.",
                "keywords": "wiring, framing",
                "source_id": c2,
                "file_path": "guide.md",
            },
        ],
    )
    (settings.data_dir / "agent_ingest" / "state.json").write_text(
        json.dumps(
            {
                "version": 1,
                "documents": {
                    doc_id: {
                        "source_file": "guide.md",
                        "category": "construction",
                        "total_batches": 1,
                        "completed_batches": [0],
                        "status": "completed",
                    }
                },
            }
        ),
        encoding="utf-8",
    )


def test_expected_embedding_dim_matches_ogr_embeddings() -> None:
    assert audit.EXPECTED_EMBEDDING_DIM == embeddings.EMBEDDING_DIM


def test_audit_empty_data_dir_is_read_only(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    assert not settings.data_dir.exists()

    report = audit.audit_ingest(settings, sample_size=5)
    assert report.status == "warn"
    assert not settings.data_dir.exists()
    categories = {f.category for f in report.findings}
    assert "fts" in categories
    assert "lightrag" in categories


def test_audit_healthy_corpus_passes_and_samples_deterministically(
    tmp_path: Path,
) -> None:
    settings = _make_settings(tmp_path)
    _build_healthy_corpus(settings)

    before_files = sorted(
        str(p.relative_to(settings.data_dir))
        for p in settings.data_dir.rglob("*")
        if p.is_file()
    )
    before_mtimes = {
        p: (settings.data_dir / p).stat().st_mtime_ns for p in before_files
    }

    report_a = audit.audit_ingest(settings, sample_size=2, seed=123)
    report_b = audit.audit_ingest(settings, sample_size=2, seed=123)

    after_files = sorted(
        str(p.relative_to(settings.data_dir))
        for p in settings.data_dir.rglob("*")
        if p.is_file()
    )
    after_mtimes = {
        p: (settings.data_dir / p).stat().st_mtime_ns for p in after_files
    }

    assert before_files == after_files
    assert before_mtimes == after_mtimes
    assert report_a.status == "ok"
    assert report_a.findings == []
    assert report_a.lightrag["chunk_coverage_pct"] == 100.0
    assert report_a.lightrag["orphan_nodes_count"] == 0
    assert [s["chunk_id"] for s in report_a.samples] == [
        s["chunk_id"] for s in report_b.samples
    ]
    assert len(report_a.samples) == 2


def test_audit_detects_parse_red_flags(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    settings.sources_dir.mkdir(parents=True, exist_ok=True)
    doc_id = "badparse1234"
    long_line = "x" * 2050
    body_text = (
        "## Bad Section\n"
        f"Corrupt char: \ufffd\n\n{long_line}\n\n"
        "| Col A | Col B |\n"
        "| --- | --- |\n"
        "| only one |\n"
    )
    md_text = (
        "---\n"
        "source_file: broken.pdf\n"
        f"doc_id: {doc_id}\n"
        'ingested_at: "2026-12-17T12:00:00Z"\n'
        "category: field\n"
        "---\n\n"
        + body_text
    )
    norm_path = settings.sources_dir / f"{doc_id}_broken.md"
    norm_path.write_text(md_text, encoding="utf-8")
    norm_doc = NormalizedDocument(
        doc_id=doc_id,
        sha256="b" * 64,
        source_file="broken.pdf",
        category="field",
        ingested_at="2026-12-17T12:00:00Z",
        normalized_path=norm_path,
        body=body_text,
        full_markdown=md_text,
    )
    conn = init_fts_db(settings.fts_db_path)
    try:
        index_document(conn, norm_doc)
    finally:
        conn.close()

    report = audit.audit_ingest(settings, sample_size=0)
    assert report.status == "warn"
    doc_meta = report.sources["per_doc"][0]
    assert doc_meta["replacement_chars"] == 1
    assert doc_meta["long_lines_count"] == 1
    assert doc_meta["ragged_table_blocks"] == 1


def test_audit_detects_store_drift_and_errors(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    doc_id = "drift1234567"
    _build_healthy_corpus(settings, doc_id=doc_id)

    # Inject cloud processing status + leftover unembedded chunk + uncovered chunk
    (settings.lightrag_store_dir / "kv_store_doc_status.json").write_text(
        json.dumps({doc_id: {"status": "processing"}}),
        encoding="utf-8",
    )
    text_chunks = json.loads(
        (settings.lightrag_store_dir / "kv_store_text_chunks.json").read_text(
            encoding="utf-8"
        )
    )
    text_chunks[f"{doc_id}-chunk-000"] = {
        "tokens": 10,
        "content": "Leftover cloud chunk",
        "chunk_order_index": 0,
        "full_doc_id": doc_id,
        "file_path": "unknown_source",
    }
    text_chunks["chunk-uncovered"] = {
        "tokens": 10,
        "content": "Table of Contents only",
        "chunk_order_index": 2,
        "full_doc_id": doc_id,
        "file_path": "guide.md",
    }
    (settings.lightrag_store_dir / "kv_store_text_chunks.json").write_text(
        json.dumps(text_chunks), encoding="utf-8"
    )

    vdb_chunks = json.loads(
        (settings.lightrag_store_dir / "vdb_chunks.json").read_text(encoding="utf-8")
    )
    vdb_chunks["data"].append(
        {"__id__": "chunk-uncovered", "full_doc_id": doc_id, "file_path": "guide.md"}
    )
    (settings.lightrag_store_dir / "vdb_chunks.json").write_text(
        json.dumps(vdb_chunks), encoding="utf-8"
    )

    # Wrong embedding dim in vdb_entities.json
    vdb_entities = json.loads(
        (settings.lightrag_store_dir / "vdb_entities.json").read_text(encoding="utf-8")
    )
    vdb_entities["embedding_dim"] = 384
    (settings.lightrag_store_dir / "vdb_entities.json").write_text(
        json.dumps(vdb_entities), encoding="utf-8"
    )

    # Add orphan nodes, duplicate names, and dangling source_id in GraphML
    _write_graphml(
        settings.lightrag_store_dir / "graph_chunk_entity_relation.graphml",
        nodes=[
            {
                "id": "Platoon Leader",
                "entity_type": "role",
                "description": "Leader of a platoon.",
                "source_id": "chunk-11111111",
            },
            {
                "id": "The Platoon Leader",
                "entity_type": "role",
                "description": "Duplicate node with leading article.",
                "source_id": "chunk-missing-999",
            },
            {
                "id": "Ranger Handbook",
                "entity_type": "publication",
                "description": "Reference manual.",
                "source_id": "chunk-22222222",
            },
            {
                "id": "Ranger Handbooks",
                "entity_type": "publication",
                "description": "Plural duplicate.",
                "source_id": "chunk-22222222",
            },
        ],
        edges=[],
    )

    report = audit.audit_ingest(settings, sample_size=5)
    assert report.status == "fail"
    assert report.lightrag["unembedded_chunk_ids_count"] == 1
    assert report.lightrag["dangling_source_ids_count"] == 1
    assert report.lightrag["orphan_nodes_count"] == 4
    assert len(report.lightrag["duplicate_entity_candidates"]) >= 2
    assert any(
        "embedding_dim=384" in f.message and f.severity == "error"
        for f in report.findings
    )
    assert any("processing" in f.message for f in report.findings)


def test_audit_handles_corrupt_json_gracefully(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    _build_healthy_corpus(settings)
    (settings.lightrag_store_dir / "vdb_chunks.json").write_text(
        "{broken json", encoding="utf-8"
    )

    report = audit.audit_ingest(settings, sample_size=2)
    assert report.status == "fail"
    assert any(
        f.severity == "error" and "vdb_chunks.json" in f.message
        for f in report.findings
    )


def test_audit_cli_json_doc_filter_and_fail_on_error(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    doc_a = "aaaa11112222"
    _build_healthy_corpus(settings, doc_id=doc_a)

    env = os.environ.copy()
    env["OGR_DATA_DIR"] = str(settings.data_dir)
    env["OGR_INBOX_DIR"] = str(settings.inbox_dir)
    env["OLLAMA_HOST"] = "http://127.0.0.1:1"

    ok_proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "ingest.audit",
            "--json",
            "--doc-id",
            doc_a,
            "--sample",
            "2",
            "--fail-on-error",
        ],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert ok_proc.returncode == 0, ok_proc.stderr
    payload = json.loads(ok_proc.stdout)
    assert payload["status"] == "ok"
    assert payload["doc_id_filter"] == doc_a
    assert len(payload["samples"]) == 2

    # Break vdb_entities embedding_dim and confirm --fail-on-error exits 1
    vdb_entities_path = settings.lightrag_store_dir / "vdb_entities.json"
    vdb_entities = json.loads(vdb_entities_path.read_text(encoding="utf-8"))
    vdb_entities["embedding_dim"] = 512
    vdb_entities_path.write_text(json.dumps(vdb_entities), encoding="utf-8")

    fail_proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "ingest.audit",
            "--json",
            "--fail-on-error",
        ],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert fail_proc.returncode == 1
    fail_payload = json.loads(fail_proc.stdout)
    assert fail_payload["status"] == "fail"
