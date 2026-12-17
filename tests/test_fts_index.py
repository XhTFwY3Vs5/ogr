"""Unit tests for ingest.fts_index and ingest.run_ingest."""

from __future__ import annotations

import logging
from pathlib import Path
import sqlite3
import zipfile

import pytest

from ingest.fts_index import (
    chunk_markdown,
    index_document,
    init_fts_db,
    is_sha256_ingested,
    strip_yaml_frontmatter,
)
from ingest.parser import normalize_document
from ingest.run_ingest import run_ingest
from ogr.config import Settings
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
        ingest_llm_base_url="https://api.deepseek.com/v1",
        ingest_llm_api_key="",
        ingest_llm_model="deepseek-chat",
        rclone_remote="remote:ogr-data",
    )


def test_init_fts_db_creates_schema_with_porter_unicode61(tmp_path: Path) -> None:
    db_path = tmp_path / "nested" / "fts.db"
    conn = init_fts_db(db_path)
    try:
        rows = conn.execute(
            "SELECT name, sql FROM sqlite_master WHERE name IN ('documents', 'chunks_fts')"
        ).fetchall()
        by_name = {row["name"]: row["sql"] for row in rows}
        assert "documents" in by_name
        assert "chunks_fts" in by_name
        assert "porter unicode61" in by_name["chunks_fts"]
    finally:
        conn.close()


def test_chunk_markdown_strips_frontmatter_tracks_headers_and_bounds(tmp_path: Path) -> None:
    long_para = " ".join(f"word{i}" for i in range(400))
    doc = (
        "---\n"
        "source_file: guide.md\n"
        "doc_id: abcdef123456\n"
        "ingested_at: 2026-12-17T00:00:00Z\n"
        "category: construction\n"
        "---\n\n"
        "## Insulation\n"
        "Use R-19 batts in 2x6 walls.\n\n"
        "---\n\n"
        f"### Long Details\n{long_para}\n"
    )

    stripped = strip_yaml_frontmatter(doc)
    assert "doc_id: abcdef123456" not in stripped
    assert "---" in stripped  # Body horizontal rule is preserved

    chunks = chunk_markdown(doc, max_chars=1200, overlap_chars=150)
    assert len(chunks) >= 3
    assert chunks[0].section_header == "Insulation"
    assert "R-19" in chunks[0].content
    assert all(len(c.content) <= 1200 for c in chunks)

    long_chunks = [c for c in chunks if c.section_header == "Long Details"]
    assert len(long_chunks) >= 2
    # Verify overlap between consecutive chunks of the oversized section
    tail_tokens = set(long_chunks[0].content[-180:].split())
    head_tokens = set(long_chunks[1].content[:180].split())
    assert len(tail_tokens & head_tokens) >= 5


def test_deduplication_and_version_replacement_with_category_isolation(
    tmp_path: Path,
) -> None:
    settings = _make_settings(tmp_path)
    (settings.inbox_dir / "construction").mkdir(parents=True)
    (settings.inbox_dir / "medical").mkdir(parents=True)

    c_file = settings.inbox_dir / "construction" / "guide.txt"
    m_file = settings.inbox_dir / "medical" / "guide.txt"
    c_file.write_text("Version 1 R-19 framing.", encoding="utf-8")
    m_file.write_text("Medical triage guide.", encoding="utf-8")

    first = run_ingest(settings, include_rag=False)
    assert (first.ingested, first.updated, first.skipped, first.failed) == (2, 0, 0, 0)

    # Re-run unchanged -> all skipped
    second = run_ingest(settings, include_rag=False)
    assert (second.ingested, second.updated, second.skipped, second.failed) == (0, 0, 2, 0)

    old_sources = list(settings.sources_dir.glob("*_guide.md"))
    assert len(old_sources) == 2

    # Update construction/guide.txt; medical/guide.txt must remain untouched
    c_file.write_text("Version 2 R-30 attic insulation.", encoding="utf-8")
    third = run_ingest(settings, include_rag=False)
    assert (third.ingested, third.updated, third.skipped, third.failed) == (0, 1, 1, 0)

    new_sources = list(settings.sources_dir.glob("*_guide.md"))
    assert len(new_sources) == 2

    conn = init_fts_db(settings.fts_db_path)
    try:
        docs = conn.execute("SELECT source_file, category FROM documents ORDER BY category").fetchall()
        assert [(r["source_file"], r["category"]) for r in docs] == [
            ("guide.txt", "construction"),
            ("guide.txt", "medical"),
        ]
        old_hits = conn.execute(
            "SELECT content FROM chunks_fts WHERE chunks_fts MATCH '\"R-19\"'"
        ).fetchall()
        assert old_hits == []
        new_hits = conn.execute(
            "SELECT content FROM chunks_fts WHERE chunks_fts MATCH '\"R-30\"'"
        ).fetchall()
        assert len(new_hits) == 1
    finally:
        conn.close()


def test_transactional_rollback_on_db_failure(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    (settings.inbox_dir / "construction").mkdir(parents=True)
    src = settings.inbox_dir / "construction" / "spec.md"
    src.write_text("## Framing\nOriginal R-19 spec.", encoding="utf-8")

    run_ingest(settings, include_rag=False)

    # Update file and normalize, then inject a trigger that aborts INSERT into chunks_fts
    src.write_text("## Framing\nUpdated R-38 spec.", encoding="utf-8")
    updated_doc = normalize_document(src, settings.inbox_dir, settings.sources_dir)

    conn = init_fts_db(settings.fts_db_path)
    try:
        conn.execute(
            """
            CREATE TRIGGER abort_doc_insert
            AFTER INSERT ON documents
            BEGIN
                SELECT RAISE(ABORT, 'simulated chunk failure');
            END;
            """
        )
        conn.commit()

        with pytest.raises(sqlite3.DatabaseError, match="simulated chunk failure"):
            index_document(conn, updated_doc)

        # Original document & chunks must remain intact after rollback
        rows = conn.execute("SELECT doc_id FROM documents").fetchall()
        assert len(rows) == 1
        assert not is_sha256_ingested(conn, updated_doc.sha256)
        hits = conn.execute(
            "SELECT content FROM chunks_fts WHERE chunks_fts MATCH '\"R-19\"'"
        ).fetchall()
        assert len(hits) == 1
    finally:
        conn.close()


def test_index_document_returns_removed_doc_ids_on_replacement(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    (settings.inbox_dir / "construction").mkdir(parents=True)
    src = settings.inbox_dir / "construction" / "spec.md"
    src.write_text("## Framing\nOriginal R-19 spec.", encoding="utf-8")
    first_doc = normalize_document(src, settings.inbox_dir, settings.sources_dir)

    src.write_text("## Framing\nUpdated R-38 spec.", encoding="utf-8")
    second_doc = normalize_document(src, settings.inbox_dir, settings.sources_dir)

    conn = init_fts_db(settings.fts_db_path)
    try:
        res1 = index_document(conn, first_doc)
        assert res1.status == "ingested"
        assert res1.removed_doc_ids == []

        res2 = index_document(conn, second_doc)
        assert res2.status == "updated"
        assert res2.removed_doc_ids == [first_doc.doc_id]
    finally:
        conn.close()


def test_run_ingest_batch_fault_isolation(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    settings = _make_settings(tmp_path)
    (settings.inbox_dir / "medical").mkdir(parents=True)

    valid_file = settings.inbox_dir / "medical" / "dosage.txt"
    valid_file.write_text("Oral rehydration solution: 1 liter clean water.", encoding="utf-8")

    bad_pdf = settings.inbox_dir / "medical" / "corrupt.pdf"
    bad_pdf.write_bytes(b"not a valid pdf header at all")

    with caplog.at_level(logging.ERROR):
        summary = run_ingest(settings, include_rag=False)

    assert summary.ingested == 1
    assert summary.failed == 1
    assert any("corrupt.pdf" in rec.message for rec in caplog.records)
    assert len(list(settings.sources_dir.glob("*.md"))) == 1


def test_run_ingest_indexes_epub_and_isolates_corrupt_epub(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    settings = _make_settings(tmp_path)
    (settings.inbox_dir / "medical").mkdir(parents=True)

    valid_epub = settings.inbox_dir / "medical" / "field_manual.epub"
    with zipfile.ZipFile(valid_epub, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip")
        zf.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0"?>'
            '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
            "<rootfiles>"
            '<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
            "</rootfiles></container>",
        )
        zf.writestr(
            "OEBPS/content.opf",
            '<?xml version="1.0"?>'
            '<package xmlns="http://www.idpf.org/2007/opf" version="3.0">'
            "<manifest>"
            '<item id="ch1" href="ch1.xhtml" media-type="application/xhtml+xml"/>'
            "</manifest>"
            '<spine><itemref idref="ch1"/></spine>'
            "</package>",
        )
        zf.writestr(
            "OEBPS/ch1.xhtml",
            "<html><body><h2>Hydration</h2><p>Mix 6 teaspoons sugar and 0.5 teaspoon salt.</p></body></html>",
        )

    bad_epub = settings.inbox_dir / "medical" / "broken.epub"
    bad_epub.write_bytes(b"not an epub zip")

    with caplog.at_level(logging.ERROR):
        summary = run_ingest(settings, include_rag=False)

    assert summary.ingested == 1
    assert summary.failed == 1
    assert any("broken.epub" in rec.message for rec in caplog.records)

    hits = search_fts(settings.fts_db_path, "teaspoons")
    assert len(hits) == 1
    assert hits[0].source_file == "field_manual.epub"
    assert hits[0].category == "medical"
