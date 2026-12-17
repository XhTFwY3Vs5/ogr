# Task 03 Proofs - SQLite FTS5 Indexer, Version Replacement, and Batch Runner

## Task Summary

This task implemented `ingest/fts_index.py` (SQLite FTS5 `documents` and `chunks_fts` schema with `porter unicode61`, YAML frontmatter stripping, `##`/`###` header-aware chunking with size/overlap bounds, SHA-256 deduplication, and transactional old-version replacement) and `ingest/run_ingest.py` (`python -m ingest.run_ingest` one-shot batch runner with per-file fault isolation).

## What This Task Proves

- `python -m ingest.run_ingest` normalizes multi-format fixtures into `data/sources/` and indexes them into `data/fts.db` (`documents` + `chunks_fts`) with parameterized SQL.
- Re-running `python -m ingest.run_ingest` on unchanged files skips all fixtures via SHA-256 deduplication with 0 duplicate rows.
- Modifying a fixture replaces its prior `documents` row, `chunks_fts` rows, and superseded `data/sources/` Markdown file while preserving same-named files in other categories.
- Malformed files are logged and isolated without aborting the rest of the batch.

## Evidence Summary

- Initial CLI ingest of 5 multi-format fixtures reported `ingested=5 updated=0 skipped=0 failed=0` and populated `5 docs, 5 chunks`.
- Re-running on the unchanged inbox reported `ingested=0 updated=0 skipped=5 failed=0` with `5 docs, 5 chunks` unchanged.
- Modifying one fixture and adding a corrupt `.pdf` reported `ingested=0 updated=1 skipped=4 failed=1`, logged the error for `corrupt.pdf`, and kept `5` normalized files in `data/sources/`.
- `.venv/bin/pytest tests/test_fts_index.py -v` passed all 5 FTS5/batch tests (and all 15 tests across the suite passed).

## Artifact: Batch ingest CLI initial run, idempotent re-run, and fault-isolated update

**What it proves:** `python -m ingest.run_ingest` handles initial multi-format ingestion, SHA-256 deduplication, version replacement, and per-file error isolation end-to-end.

**Why it matters:** Confirms the on-grid ingestion pipeline is idempotent, version-safe, and resilient to individual corrupt files.

**Command:**

```bash
OGR_INBOX_DIR=<tmp_inbox> OGR_DATA_DIR=<tmp_data> .venv/bin/python -m ingest.run_ingest
```

**Result summary:** Run 1 ingested 5 documents (`5 docs, 5 chunks`); Run 2 skipped all 5 unchanged documents; Run 3 updated 1 modified document, replaced its superseded file in `data/sources/`, and logged 1 malformed PDF failure without aborting the batch.

```text
=== RUN 1: Initial Multi-Format Ingest ===
Ingest summary: ingested=5 updated=0 skipped=0 failed=0
DB counts after Run 1: 5 docs, 5 chunks
=== RUN 2: Idempotent Re-run ===
Ingest summary: ingested=0 updated=0 skipped=5 failed=0
DB counts after Run 2: 5 docs, 5 chunks
=== RUN 3: Update Fixture + Malformed PDF ===
STDERR: ERROR __main__: Failed to ingest <tmp_inbox>/medical/corrupt.pdf: Failed to open file '<tmp_inbox>/medical/corrupt.pdf' as type pdf.
STDOUT: Ingest summary: ingested=0 updated=1 skipped=4 failed=1
Normalized files in data/sources/: 5
```

## Artifact: FTS5 indexer and batch runner unit tests

**What it proves:** `ingest/fts_index.py` and `ingest/run_ingest.py` satisfy schema, chunking bounds, deduplication, category-isolated version replacement, transactional rollback, and fault isolation requirements.

**Why it matters:** Verifies correctness of transactional invariants and edge cases that are hard to trigger manually.

**Command:**

```bash
.venv/bin/pytest tests/test_fts_index.py -v
```

**Result summary:** All 5 tests passed in 0.52s (15/15 total across the repository).

```text
============================= test session starts ==============================
platform linux -- Python 3.12.3, pytest-9.2.0, pluggy-1.7.0 -- /home/nick/git/ogr/.venv/bin/python3
cachedir: .pytest_cache
rootdir: /home/nick/git/ogr
configfile: pyproject.toml
collecting ... 
collected 5 items                                                              

tests/test_fts_index.py::test_init_fts_db_creates_schema_with_porter_unicode61 PASSED [ 20%]
tests/test_fts_index.py::test_chunk_markdown_strips_frontmatter_tracks_headers_and_bounds PASSED [ 40%]
tests/test_fts_index.py::test_deduplication_and_version_replacement_with_category_isolation PASSED [ 60%]
tests/test_fts_index.py::test_transactional_rollback_on_db_failure PASSED [ 80%]
tests/test_fts_index.py::test_run_ingest_batch_fault_isolation PASSED    [100%]

============================== 5 passed in 0.52s ===============================
```

## Reviewer Conclusion

Task 03 establishes a transactional, idempotent SQLite FTS5 indexing pipeline and fault-isolated batch runner ready for off-grid search and diagnostics in Task 04.
