"""One-shot batch ingestion runner (`python -m ingest.run_ingest`)."""

from __future__ import annotations

from dataclasses import dataclass
import logging
from pathlib import Path

from ingest.fts_index import index_document, init_fts_db, is_sha256_ingested
from ingest.parser import SUPPORTED_EXTENSIONS, compute_sha256, normalize_document
from ogr.config import Settings, load_settings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class IngestSummary:
    """Counts produced by a single batch ingest run."""

    ingested: int
    updated: int
    skipped: int
    failed: int


def run_ingest(settings: Settings | None = None) -> IngestSummary:
    """Scan OGR_INBOX_DIR, normalize supported files, and index them into SQLite FTS5."""
    cfg = settings if settings is not None else load_settings()
    cfg.sources_dir.mkdir(parents=True, exist_ok=True)
    conn = init_fts_db(cfg.fts_db_path)

    ingested = 0
    updated = 0
    skipped = 0
    failed = 0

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
                elif result.status == "updated":
                    updated += 1
                else:
                    skipped += 1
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

    print(
        f"Ingest summary: ingested={ingested} updated={updated} skipped={skipped} failed={failed}"
    )
    return IngestSummary(
        ingested=ingested, updated=updated, skipped=skipped, failed=failed
    )


def main() -> int:
    """CLI entry point for `python -m ingest.run_ingest`."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(levelname)s %(name)s: %(message)s",
    )
    run_ingest()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
