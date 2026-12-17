# Task 04 Proofs - Off-Grid FTS5 Search, Baseline Diagnostics, and Offline Smoke Suite

## Task Summary

This task implemented `ogr/fts.py` (safe FTS5 `MATCH` token escaping and zero-network BM25 search), completed `ogr search` and `ogr stats` in `ogr/cli.py` with Rich formatting and graceful offline/missing-DB handling, and added the offline end-to-end smoke test suite in `tests/test_smoke.py`.

## What This Task Proves

- `ogr search "R-19" --category construction --limit 5` executes completely offline in `<50ms` (observed `0.69 ms`) and renders verbatim snippets with `source_file`, `category`, and `section_header`.
- Hyphenated technical terms (`R-19`, `12-AWG`), commas (`4,000 ft MSL`), and FTS5 operator keywords (`NOT`, `OR`, `*`) execute safely without SQLite FTS5 syntax errors.
- `ogr stats` reports indexed document count, FTS5 chunk count, `fts.db` and `data/` disk sizes, configured `EMBED_MODEL` and `QUERY_LLM_MODEL`, and `unreachable (offline)` cleanly when Ollama is unavailable or `data/` is uninitialized.
- `pytest tests/test_smoke.py` passes offline with zero network calls during `ogr search`.

## Evidence Summary

- `ogr search "R-19" --category construction --limit 5` returned 1 match in `0.69 ms` with highlighted `[R-19]` snippet and provenance metadata.
- `ogr stats` rendered a Rich diagnostics table showing `2` documents, `4` FTS5 chunks, `36.0 KB` DB size, `nomic-embed-text`, `qwen3:8b`, and `unreachable (offline)`.
- Missing-DB `ogr search` and uninitialized-`data/` `ogr stats` both exited with code 0 and clear messages.
- `.venv/bin/pytest tests/test_smoke.py -v` passed all 4 smoke tests, and `.venv/bin/pytest -v` passed all 19 tests across the entire repository.

## Artifact: Offline `ogr search` CLI output (`<50ms`, provenance, missing DB)

**What it proves:** `ogr search` returns BM25-ranked verbatim snippets with `source_file`, `category`, and `section_header` in `<50ms` offline, and handles missing `fts.db` gracefully.

**Why it matters:** Delivers the zero-LLM, zero-hallucination exact lookup workflow for field operators.

**Command:**

```bash
OLLAMA_HOST=http://127.0.0.1:1 OGR_DATA_DIR=<tmp_data> .venv/bin/ogr search "R-19" --category construction --limit 5
```

**Result summary:** Returned 1 match in `0.69 ms` from `framing.md` (`construction`, `Wall Insulation`); missing DB exited cleanly with an actionable message.

```text
Found 1 match(es) for 'R-19' in 0.69 ms
╭─ [1] framing.md  |  category: construction  |  section: Wall Insulation ─────╮
│ ## Wall Insulation                                                           │
│ Use [R-19] fiberglass batts in 2x6 cavities.                                 │
╰──────────────────────────────────────────────────────────────────────────────╯

=== Missing DB state ===
FTS5 database not found at <tmp_empty_data>/fts.db. Run 
`python -m ingest.run_ingest` first.
```

## Artifact: Offline `ogr stats` CLI output (populated and uninitialized)

**What it proves:** `ogr stats` displays corpus counts, disk sizes, configured Ollama models, and `unreachable (offline)` reachability status without crashing offline.

**Why it matters:** Gives maintainers immediate readiness diagnostics before going off-grid.

**Command:**

```bash
OLLAMA_HOST=http://127.0.0.1:1 OGR_DATA_DIR=<tmp_data> .venv/bin/ogr stats
```

**Result summary:** Rendered Rich diagnostics tables for both populated (`2` docs, `4` chunks, `36.0 KB` DB) and uninitialized (`0` docs, `0` chunks, `0 B`) states with `unreachable (offline)`.

```text
              OGR Corpus & Environment Diagnostics               
┏━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┓
┃ Metric              ┃ Value                                   ┃
┡━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┩
│ Indexed documents   │ 2                                       │
│ FTS5 chunks         │ 4                                       │
│ FTS5 DB path        │ <tmp_data>/fts.db                       │
│ FTS5 DB size        │ 36.0 KB                                 │
│ Data directory size │ 36.5 KB                                 │
│ EMBED_MODEL         │ nomic-embed-text                        │
│ QUERY_LLM_MODEL     │ qwen3:8b                                │
│ OLLAMA_HOST         │ http://127.0.0.1:1                      │
│ Ollama reachability │ unreachable (offline)                   │
└─────────────────────┴─────────────────────────────────────────┘
```

## Artifact: Offline smoke test suite and full repository test run

**What it proves:** End-to-end ingestion, SHA-256 deduplication, old-version replacement, safe FTS5 escaping, `<50ms` search latency, zero-network `ogr search`, and CLI commands all pass automated offline verification.

**Why it matters:** Confirms all Spec 01 requirements work together with zero cloud API keys or running Ollama daemon.

**Command:**

```bash
.venv/bin/pytest tests/test_smoke.py -v && .venv/bin/pytest -v
```

**Result summary:** `tests/test_smoke.py` passed 4/4 tests in 0.80s, and the full suite passed 19/19 tests in 1.51s.

```text
============================= test session starts ==============================
platform linux -- Python 3.12.3, pytest-9.2.0, pluggy-1.7.0 -- /home/nick/git/ogr/.venv/bin/python3
cachedir: .pytest_cache
rootdir: /home/nick/git/ogr
configfile: pyproject.toml
collecting ... 
collected 4 items                                                              

tests/test_smoke.py::test_build_fts5_match_query_escapes_technical_terms_and_operators PASSED [ 25%]
tests/test_smoke.py::test_end_to_end_ingest_dedup_replacement_and_fast_search PASSED [ 50%]
tests/test_smoke.py::test_ogr_search_makes_zero_network_calls PASSED     [ 75%]
tests/test_smoke.py::test_cli_help_search_and_stats_offline PASSED       [100%]

============================== 4 passed in 0.80s ===============================

19 passed in 1.51s (full suite)
```

## Reviewer Conclusion

Task 04 completes Spec 01 (`01-spec-core-ingest-and-fts`) with a verified, sub-millisecond off-grid FTS5 search CLI, offline diagnostics, and a 19-test automated suite ready for Phase 4 validation.
