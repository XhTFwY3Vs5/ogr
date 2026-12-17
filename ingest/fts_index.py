"""SQLite FTS5 initializer, header-aware Markdown chunker, and transactional indexer."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import re
import sqlite3
from typing import Literal

from ingest.parser import NormalizedDocument

_FRONTMATTER_RE = re.compile(r"\A---\r?\n.*?\r?\n---(?:\r?\n|\Z)", re.DOTALL)
_HEADER_RE = re.compile(r"^(#{1,3})\s+(.+?)\s*$")


@dataclass(frozen=True)
class Chunk:
    """A section-aware text chunk for FTS5 indexing."""

    section_header: str
    content: str


@dataclass(frozen=True)
class IndexResult:
    """Outcome of indexing a single NormalizedDocument."""

    status: Literal["ingested", "updated", "skipped"]
    removed_paths: list[Path]
    chunk_count: int
    removed_doc_ids: list[str] = field(default_factory=list)


def init_fts_db(db_path: Path) -> sqlite3.Connection:
    """Initialize SQLite FTS5 database and return an open connection."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS documents (
            doc_id TEXT PRIMARY KEY,
            sha256 TEXT UNIQUE,
            source_file TEXT,
            category TEXT,
            ingested_at TEXT,
            normalized_path TEXT
        )
        """
    )
    conn.execute(
        """
        CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
            doc_id UNINDEXED,
            source_file UNINDEXED,
            category UNINDEXED,
            section_header,
            content,
            tokenize='porter unicode61'
        )
        """
    )
    conn.commit()
    return conn


def strip_yaml_frontmatter(markdown_text: str) -> str:
    """Remove a leading YAML frontmatter block while preserving body horizontal rules."""
    stripped = _FRONTMATTER_RE.sub("", markdown_text, count=1)
    return stripped.lstrip("\r\n")


def _split_sections(body: str) -> list[tuple[str, str]]:
    sections: list[tuple[str, str]] = []
    current_header = ""
    buffer: list[str] = []
    in_fence = False

    for line in body.splitlines():
        trimmed = line.strip()
        if trimmed.startswith("```"):
            in_fence = not in_fence
            buffer.append(line)
            continue

        if not in_fence:
            match = _HEADER_RE.match(line)
            if match:
                hashes, title = match.group(1), match.group(2).strip()
                if len(hashes) in (2, 3):
                    text = "\n".join(buffer).strip()
                    if text:
                        sections.append((current_header, text))
                    current_header = title
                    buffer = [line]
                    continue
                if len(hashes) == 1 and not current_header and not "\n".join(buffer).strip():
                    current_header = title

        buffer.append(line)

    tail = "\n".join(buffer).strip()
    if tail:
        sections.append((current_header, tail))
    return sections


def _split_with_overlap(text: str, max_chars: int, overlap_chars: int) -> list[str]:
    if max_chars <= 0:
        raise ValueError("max_chars must be positive")
    if overlap_chars < 0 or overlap_chars >= max_chars:
        raise ValueError("overlap_chars must satisfy 0 <= overlap_chars < max_chars")

    if len(text) <= max_chars:
        return [text]

    windows: list[str] = []
    start = 0
    total_len = len(text)

    while start < total_len:
        end = min(start + max_chars, total_len)
        if end < total_len:
            min_break = start + max(1, max_chars // 2)
            split_pos = -1
            for sep in ("\n\n", "\n", " "):
                candidate = text.rfind(sep, min_break, end)
                if candidate > start:
                    split_pos = candidate
                    break
            if split_pos > start:
                end = split_pos

        piece = text[start:end].strip()
        if piece:
            windows.append(piece)

        if end >= total_len:
            break

        next_start = max(end - overlap_chars, start + 1)
        # Advance past leading whitespace at next_start when possible without stalling
        while next_start < end and text[next_start].isspace():
            next_start += 1
        start = next_start

    return windows


def chunk_markdown(
    markdown_text: str,
    max_chars: int = 1200,
    overlap_chars: int = 150,
) -> list[Chunk]:
    """Strip YAML frontmatter and chunk Markdown by ##/### headers with size/overlap caps."""
    body = strip_yaml_frontmatter(markdown_text).strip()
    if not body:
        return []

    chunks: list[Chunk] = []
    for section_header, section_text in _split_sections(body):
        for piece in _split_with_overlap(section_text, max_chars=max_chars, overlap_chars=overlap_chars):
            chunks.append(Chunk(section_header=section_header, content=piece))
    return chunks


def is_sha256_ingested(conn: sqlite3.Connection, sha256: str) -> bool:
    """Return True if a document with the given SHA-256 hash is already indexed."""
    row = conn.execute(
        "SELECT 1 FROM documents WHERE sha256 = ? LIMIT 1",
        (sha256,),
    ).fetchone()
    return row is not None


def index_document(
    conn: sqlite3.Connection,
    doc: NormalizedDocument,
    max_chars: int = 1200,
    overlap_chars: int = 150,
) -> IndexResult:
    """Index a NormalizedDocument atomically, replacing older versions of (source_file, category)."""
    if is_sha256_ingested(conn, doc.sha256):
        return IndexResult(
            status="skipped",
            removed_paths=[],
            chunk_count=0,
            removed_doc_ids=[],
        )

    chunks = chunk_markdown(
        doc.full_markdown,
        max_chars=max_chars,
        overlap_chars=overlap_chars,
    )

    superseded_paths: list[Path] = []
    superseded_doc_ids: list[str] = []
    had_prior = False

    try:
        prior_rows = conn.execute(
            """
            SELECT doc_id, normalized_path
            FROM documents
            WHERE source_file = ? AND category = ? AND sha256 != ?
            """,
            (doc.source_file, doc.category, doc.sha256),
        ).fetchall()

        if prior_rows:
            had_prior = True
            for row in prior_rows:
                prior_doc_id = row["doc_id"]
                prior_path_str = row["normalized_path"]
                superseded_doc_ids.append(str(prior_doc_id))
                conn.execute(
                    "DELETE FROM chunks_fts WHERE doc_id = ?",
                    (prior_doc_id,),
                )
                conn.execute(
                    "DELETE FROM documents WHERE doc_id = ?",
                    (prior_doc_id,),
                )
                if prior_path_str:
                    superseded_paths.append(Path(prior_path_str))

        conn.execute(
            """
            INSERT INTO documents (doc_id, sha256, source_file, category, ingested_at, normalized_path)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                doc.doc_id,
                doc.sha256,
                doc.source_file,
                doc.category,
                doc.ingested_at,
                str(doc.normalized_path),
            ),
        )

        for chunk in chunks:
            conn.execute(
                """
                INSERT INTO chunks_fts (doc_id, source_file, category, section_header, content)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    doc.doc_id,
                    doc.source_file,
                    doc.category,
                    chunk.section_header,
                    chunk.content,
                ),
            )

        conn.commit()
    except Exception:
        conn.rollback()
        raise

    removed_paths: list[Path] = []
    new_resolved = doc.normalized_path.resolve()
    for old_path in superseded_paths:
        try:
            if old_path.exists() and old_path.resolve() != new_resolved:
                old_path.unlink()
                removed_paths.append(old_path)
        except OSError:
            pass

    return IndexResult(
        status="updated" if had_prior else "ingested",
        removed_paths=removed_paths,
        chunk_count=len(chunks),
        removed_doc_ids=superseded_doc_ids,
    )
