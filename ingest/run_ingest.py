"""One-shot batch ingestion runner (`python -m ingest.run_ingest`)."""

from __future__ import annotations

import argparse
import asyncio
from dataclasses import dataclass
import logging
from pathlib import Path
import sys

from ingest.fts_index import index_document, init_fts_db, is_sha256_ingested
from ingest.parser import SUPPORTED_EXTENSIONS, compute_sha256, normalize_document
from ogr.config import Settings, load_settings

logger = logging.getLogger(__name__)

PLACEHOLDER_API_KEYS: frozenset[str] = frozenset(
    {"", "your_api_key_here", "your-api-key-here"}
)


def is_ingest_api_key_configured(api_key: str) -> bool:
    """Return True if INGEST_LLM_API_KEY is non-empty and not a known placeholder."""
    return api_key.strip().lower() not in PLACEHOLDER_API_KEYS


@dataclass(frozen=True)
class IngestSummary:
    """Counts produced by a single batch ingest run."""

    ingested: int
    updated: int
    skipped: int
    failed: int
    rag_ingested: int = 0
    rag_failed: int = 0
    rag_deleted: int = 0
    rag_error: str | None = None


def run_ingest(
    settings: Settings | None = None,
    include_rag: bool = True,
) -> IngestSummary:
    """Scan OGR_INBOX_DIR, normalize supported files, and index into FTS5 + LightRAG."""
    cfg = settings if settings is not None else load_settings()
    cfg.sources_dir.mkdir(parents=True, exist_ok=True)
    conn = init_fts_db(cfg.fts_db_path)

    ingested = 0
    updated = 0
    skipped = 0
    failed = 0
    pending_rag_paths: list[Path] = []
    superseded_doc_ids: list[str] = []

    try:
        if not cfg.inbox_dir.is_dir():
            print(
                f"Ingest summary: ingested={ingested} updated={updated} skipped={skipped} failed={failed}"
            )
            return IngestSummary(
                ingested=ingested, updated=updated, skipped=skipped, failed=failed
            )

        candidates = sorted(
            path
            for path in cfg.inbox_dir.rglob("*")
            if path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS
        )

        for file_path in candidates:
            written_path: Path | None = None
            try:
                sha256 = compute_sha256(file_path)
                if is_sha256_ingested(conn, sha256):
                    skipped += 1
                    continue

                doc = normalize_document(file_path, cfg.inbox_dir, cfg.sources_dir)
                written_path = doc.normalized_path
                result = index_document(conn, doc)

                if result.status == "ingested":
                    ingested += 1
                    pending_rag_paths.append(doc.normalized_path)
                elif result.status == "updated":
                    updated += 1
                    pending_rag_paths.append(doc.normalized_path)
                else:
                    skipped += 1

                if result.removed_doc_ids:
                    superseded_doc_ids.extend(result.removed_doc_ids)
            except Exception as exc:
                failed += 1
                logger.error("Failed to ingest %s: %s", file_path, exc)
                if written_path is not None and written_path.exists():
                    try:
                        written_path.unlink()
                    except OSError:
                        pass
    finally:
        conn.close()

    rag_ingested = 0
    rag_failed = 0
    rag_deleted = 0
    rag_error: str | None = None

    if include_rag and (pending_rag_paths or superseded_doc_ids):
        if not is_ingest_api_key_configured(cfg.ingest_llm_api_key):
            rag_error = (
                "INGEST_LLM_API_KEY is missing or still set to a placeholder in .env. "
                "Set a valid INGEST_LLM_API_KEY for cloud LightRAG extraction, or re-run with --fts-only."
            )
            rag_failed = len(pending_rag_paths)
            logger.error(rag_error)
            print(f"Error: {rag_error}", file=sys.stderr)
        else:
            from ingest.rag_index import ingest_documents

            rag_result = asyncio.run(
                ingest_documents(
                    pending_rag_paths,
                    settings=cfg,
                    superseded_doc_ids=superseded_doc_ids,
                )
            )
            rag_ingested = rag_result.ingested
            rag_failed = rag_result.failed
            rag_deleted = rag_result.deleted

    print(
        "Ingest summary: "
        f"ingested={ingested} updated={updated} skipped={skipped} failed={failed} "
        f"rag_ingested={rag_ingested} rag_failed={rag_failed} rag_deleted={rag_deleted}"
    )
    return IngestSummary(
        ingested=ingested,
        updated=updated,
        skipped=skipped,
        failed=failed,
        rag_ingested=rag_ingested,
        rag_failed=rag_failed,
        rag_deleted=rag_deleted,
        rag_error=rag_error,
    )


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m ingest.run_ingest",
        description="Normalize inbox documents into SQLite FTS5 and LightRAG knowledge-graph stores.",
    )
    parser.add_argument(
        "--fts-only",
        action="store_true",
        help="Index into local SQLite FTS5 only; skip cloud LightRAG extraction and local embeddings.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for `python -m ingest.run_ingest`."""
    args = _build_arg_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.INFO,
        format="%(levelname)s %(name)s: %(message)s",
    )
    summary = run_ingest(include_rag=not args.fts_only)
    if summary.rag_error is not None:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
