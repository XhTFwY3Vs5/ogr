"""Off-grid, zero-network SQLite FTS5 keyword search helper."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import sqlite3


@dataclass(frozen=True)
class SearchResult:
    """Single BM25-ranked FTS5 match."""

    doc_id: str
    source_file: str
    category: str
    section_header: str
    snippet: str
    rank: float


def build_fts5_match_query(raw_query: str) -> str:
    """Escape and quote whitespace-separated tokens for safe SQLite FTS5 MATCH queries."""
    tokens = raw_query.strip().split()
    if not tokens:
        return ""
    quoted = ['"' + token.replace('"', '""') + '"' for token in tokens]
    return " ".join(quoted)


def search_fts(
    db_path: Path,
    query: str,
    limit: int = 5,
    category: str | None = None,
) -> list[SearchResult]:
    """Run a strictly local, BM25-ranked FTS5 search against data/fts.db."""
    if limit <= 0 or not db_path.is_file():
        return []

    match_expr = build_fts5_match_query(query)
    if not match_expr:
        return []

    sql = (
        "SELECT doc_id, source_file, category, section_header, "
        "snippet(chunks_fts, 4, '[', ']', '...', 24) AS snippet, "
        "bm25(chunks_fts) AS rank "
        "FROM chunks_fts "
        "WHERE chunks_fts MATCH ?"
    )
    params: list[object] = [match_expr]

    if category is not None and category.strip() != "":
        sql += " AND category = ?"
        params.append(category.strip())

    sql += " ORDER BY bm25(chunks_fts) ASC LIMIT ?"
    params.append(limit)

    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(sql, params).fetchall()
    finally:
        conn.close()

    return [
        SearchResult(
            doc_id=row["doc_id"],
            source_file=row["source_file"],
            category=row["category"],
            section_header=row["section_header"] or "",
            snippet=row["snippet"] or "",
            rank=float(row["rank"]),
        )
        for row in rows
    ]
