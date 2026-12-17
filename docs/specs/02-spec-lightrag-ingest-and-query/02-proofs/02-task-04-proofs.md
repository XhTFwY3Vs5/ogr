# Task 04 Proofs - Default & `ask` CLI, LightRAG Diagnostics, and Offline Smoke Suite

## Task Summary

This task implemented `DefaultAskGroup(TyperGroup)` in `ogr/cli.py` to route `ogr "question"` transparently to `ogr ask "question"`, added the `ask` command with lazy `ogr.rag` imports, Rich Markdown rendering, and clean non-traceback error exits, extended `ogr stats` with LightRAG store status and size, expanded `tests/test_smoke.py`, and verified `<50ms` zero-network/zero-`lightrag`-import `ogr search` behavior.

## What This Task Proves

- `ogr --help` exits with code 0, documents `ogr "question"` default query usage, and lists `ask`, `search`, and `stats`.
- `ogr ask --help` exits with code 0 and documents `--mode` and `--with-fts`.
- `ogr stats` runs offline and displays `LightRAG store status` and `LightRAG store size` alongside all Spec 01 diagnostics.
- `ogr "question"` and `ogr ask "question"` route identically, render Rich Markdown, and exit cleanly without raw Python tracebacks on blank queries, invalid modes, missing stores, or unreachable Ollama.
- `ogr search` remains `<50ms`, makes zero network calls, and never imports `lightrag` or `ogr.rag`.
- The full offline test suite (`.venv/bin/pytest -v`) passes all 45 tests with exit code 0.

## Evidence Summary

- `.venv/bin/ogr --help` and `.venv/bin/ogr ask --help` exited with code 0 listing all expected commands and options.
- `OGR_DATA_DIR=/tmp/ogr_smoke_stats OLLAMA_HOST=http://127.0.0.1:1 .venv/bin/ogr stats` exited with code 0 offline, displaying `LightRAG store status: not initialized`, `LightRAG store size: 0 B`, and all Spec 01 rows.
- `.venv/bin/pytest -v` passed all 45 unit and smoke tests in 4.28s offline with zero cloud API keys and no running Ollama server.

## Artifact: `ogr --help`, `ogr ask --help`, and offline `ogr stats` CLI output

**What it proves:** Root CLI help, `ask` subcommand options, and `ogr stats` LightRAG diagnostics all work offline.

**Why it matters:** Confirms operators can discover and invoke `ogr "question"`, `ogr ask`, `ogr search`, and `ogr stats` without network access or Ollama running.

**Command:**

```bash
.venv/bin/ogr --help
.venv/bin/ogr ask --help
OGR_DATA_DIR=/tmp/ogr_smoke_stats OLLAMA_HOST=http://127.0.0.1:1 .venv/bin/ogr stats
```

**Result summary:** All three CLI commands exited with code 0 and rendered the expected commands, flags, and LightRAG diagnostics table.

```text
 Usage: ogr [OPTIONS] COMMAND [ARGS]...

 Off-Grid RAG CLI: query with `ogr "question"` (or `ogr ask`), run instant FTS5
 search, and inspect local diagnostics.

╭─ Commands ───────────────────────────────────────────────────────────────────╮
│ ask     Synthesize an off-grid BLUF answer using LightRAG and local Ollama.  │
│ search  Run an off-grid, zero-LLM SQLite FTS5 keyword search.                │
│ stats   Display corpus statistics, configured models, and Ollama             │
│         reachability.                                                        │
╰──────────────────────────────────────────────────────────────────────────────╯

         OGR Corpus & Environment Diagnostics          
┏━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┓
┃ Metric                ┃ Value                       ┃
┡━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┩
│ Indexed documents     │ 0                           │
│ FTS5 chunks           │ 0                           │
│ FTS5 DB path          │ /tmp/ogr_smoke_stats/fts.db │
│ FTS5 DB size          │ 0 B                         │
│ LightRAG store status │ not initialized             │
│ LightRAG store size   │ 0 B                         │
│ Data directory size   │ 0 B                         │
│ EMBED_MODEL           │ nomic-embed-text            │
│ QUERY_LLM_MODEL       │ qwen3:8b                    │
│ OLLAMA_HOST           │ http://127.0.0.1:1          │
│ Ollama reachability   │ unreachable (offline)       │
└───────────────────────┴─────────────────────────────┘
```

## Artifact: Full offline unit and smoke test suite

**What it proves:** All 45 tests across config, parser, FTS5, LightRAG indexer, batch runner, BLUF prompts, off-grid query engine, CLI routing, error ergonomics, embedding parity, and `<50ms` zero-network/zero-`lightrag`-import `ogr search` pass offline.

**Why it matters:** Provides complete automated regression protection for Spec 01 and Spec 02 without requiring cloud API keys or an Ollama server.

**Command:**

```bash
.venv/bin/pytest -v
```

**Result summary:** All 45 tests passed in 4.28s with exit code 0.

```text
============================= test session starts ==============================
platform linux -- Python 3.12.3, pytest-9.2.0, pluggy-1.7.0 -- /home/nick/git/ogr/.venv/bin/python3
cachedir: .pytest_cache
rootdir: /home/nick/git/ogr
configfile: pyproject.toml
testpaths: tests
plugins: anyio-4.16.0
collecting ... 
collected 45 items                                                             

...
tests/test_smoke.py::test_build_fts5_match_query_escapes_technical_terms_and_operators PASSED [ 86%]
tests/test_smoke.py::test_end_to_end_ingest_dedup_replacement_and_fast_search PASSED [ 88%]
tests/test_smoke.py::test_ogr_search_makes_zero_network_calls_and_does_not_import_lightrag PASSED [ 91%]
tests/test_smoke.py::test_cli_help_search_and_stats_offline PASSED       [ 93%]
tests/test_smoke.py::test_default_root_and_ask_routing_with_rich_markdown PASSED [ 95%]
tests/test_smoke.py::test_ask_cli_error_ergonomics_without_tracebacks PASSED [ 97%]
tests/test_smoke.py::test_mocked_lightrag_ingest_to_query_embedding_parity PASSED [100%]

============================== 45 passed in 4.28s ==============================
```

## Reviewer Conclusion

Task 4.0 is complete and verified: default and `ask` CLI querying, LightRAG `stats` diagnostics, lazy RAG loading, and the expanded 45-test offline smoke suite all pass cleanly.
