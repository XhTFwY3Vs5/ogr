# Task 02 Proofs - Batch Runner LightRAG Integration and Superseded Cleanup

## Task Summary

This task extended `IndexResult` in `ingest/fts_index.py` with `removed_doc_ids`, updated `ingest/run_ingest.py` to orchestrate FTS5 + LightRAG batch ingestion by default with superseded `doc_id` cleanup and `INGEST_LLM_API_KEY` validation, added the `--fts-only` CLI flag, and verified all behaviors offline in `tests/test_run_ingest.py` and `tests/test_fts_index.py`.

## What This Task Proves

- `python -m ingest.run_ingest --help` exits with code 0 and documents `--fts-only`.
- `ingest/fts_index.py` records superseded `doc_id`s in `IndexResult.removed_doc_ids` when `(source_file, category)` files are updated.
- `ingest/run_ingest.py` runs FTS5 + LightRAG by default, propagates superseded `doc_id`s, skips unchanged SHA-256 files without cloud calls, fails cleanly without raw tracebacks when `INGEST_LLM_API_KEY` is missing or a placeholder, and supports `--fts-only` / `include_rag=False` with zero network calls.

## Evidence Summary

- `.venv/bin/python -m ingest.run_ingest --help` exited with code 0 and displayed `--fts-only`.
- `.venv/bin/pytest tests/test_run_ingest.py tests/test_fts_index.py -v` passed all 12 tests in 2.61s offline.
- `.venv/bin/pytest -v` passed all 29 repository tests in 3.60s.

## Artifact: `python -m ingest.run_ingest --help` CLI output

**What it proves:** The batch runner exposes `--fts-only` and clean help output.

**Why it matters:** Gives operators an explicit zero-network FTS5-only escape hatch.

**Command:**

```bash
.venv/bin/python -m ingest.run_ingest --help
```

**Result summary:** Exits with code 0 and documents `--fts-only`.

```text
usage: python -m ingest.run_ingest [-h] [--fts-only]

Normalize inbox documents into SQLite FTS5 and LightRAG knowledge-graph
stores.

options:
  -h, --help  show this help message and exit
  --fts-only  Index into local SQLite FTS5 only; skip cloud LightRAG
              extraction and local embeddings.
```

## Artifact: Offline batch runner and FTS5 index tests

**What it proves:** Default FTS5 + LightRAG orchestration, superseded `doc_id` propagation, SHA-256 deduplication, missing/placeholder `INGEST_LLM_API_KEY` error handling, and `--fts-only` zero-network execution all pass offline.

**Why it matters:** Confirms incremental updates clean up stale graph entries and offline runs never touch the network.

**Command:**

```bash
.venv/bin/pytest tests/test_run_ingest.py tests/test_fts_index.py -v
```

**Result summary:** All 12 tests across `tests/test_run_ingest.py` and `tests/test_fts_index.py` passed with exit code 0.

```text
============================= test session starts ==============================
platform linux -- Python 3.12.3, pytest-9.2.0, pluggy-1.7.0 -- /home/nick/git/ogr/.venv/bin/python3
cachedir: .pytest_cache
rootdir: /home/nick/git/ogr
configfile: pyproject.toml
plugins: anyio-4.16.0
collecting ... 
collecting 6 items                                                             
collected 12 items                                                             

tests/test_run_ingest.py::test_run_ingest_orchestrates_fts_and_rag_with_superseded_cleanup_and_dedup PASSED [  8%]
tests/test_run_ingest.py::test_run_ingest_missing_or_placeholder_api_key_returns_actionable_error[] PASSED [ 16%]
tests/test_run_ingest.py::test_run_ingest_missing_or_placeholder_api_key_returns_actionable_error[   ] PASSED [ 25%]
tests/test_run_ingest.py::test_run_ingest_missing_or_placeholder_api_key_returns_actionable_error[your_api_key_here] PASSED [ 33%]
tests/test_run_ingest.py::test_run_ingest_fts_only_cli_and_flag_make_zero_network_calls PASSED [ 41%]
tests/test_run_ingest.py::test_run_ingest_cli_help_lists_fts_only PASSED [ 50%]
tests/test_fts_index.py::test_init_fts_db_creates_schema_with_porter_unicode61 PASSED [ 58%]
tests/test_fts_index.py::test_chunk_markdown_strips_frontmatter_tracks_headers_and_bounds PASSED [ 66%]
tests/test_fts_index.py::test_deduplication_and_version_replacement_with_category_isolation PASSED [ 75%]
tests/test_fts_index.py::test_transactional_rollback_on_db_failure PASSED [ 83%]
tests/test_fts_index.py::test_index_document_returns_removed_doc_ids_on_replacement PASSED [ 91%]
tests/test_fts_index.py::test_run_ingest_batch_fault_isolation PASSED    [100%]

============================== 12 passed in 2.61s ==============================
```

## Reviewer Conclusion

Task 2.0 is complete and verified: batch ingestion orchestrates FTS5 and LightRAG with superseded `doc_id` cleanup, actionable missing-key handling, `--fts-only` offline support, and 29 passing repository tests.
