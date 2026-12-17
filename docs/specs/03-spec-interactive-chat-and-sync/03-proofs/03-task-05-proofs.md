# Task 05 Proofs - CLI Integration, `ogr search` Isolation, and Full Offline Smoke Suite

## Task Summary

This task updated the top-level `ogr` CLI help text in `ogr/cli.py`, expanded `tests/test_smoke.py` to verify all five commands (`ask`, `chat`, `search`, `sync`, `stats`), verified `DefaultAskGroup` routing without misrouting `chat`/`sync` to `ask`, confirmed `ogr search` never imports `lightrag`, `ogr.rag`, `prompt_toolkit`, `ogr.chat`, or `ogr.sync`, added an offline home/workspace hygiene test, and ran the full 72-test suite offline.

## What This Task Proves

- `.venv/bin/ogr --help` exits 0, documents `ogr "question"`/`ogr ask`, `ogr chat`, `ogr search`, `ogr sync --dry-run`, and `ogr stats`, and lists all five subcommands.
- `ogr chat` and `ogr sync` route to `ogr.chat.run_chat` and `ogr.sync.run_sync`, while `ogr "what is R-19"` continues routing to `ask`.
- A fresh subprocess invocation of `ogr search` imports none of `lightrag`, `ogr.rag`, `prompt_toolkit`, `ogr.chat`, or `ogr.sync`.
- Timing decision (Audit FLAG 2 / Task 5.4): `search_fts(...)` executes in `0.47 ms` (well under `<50ms`, enforced in `test_end_to_end_ingest_dedup_replacement_and_fast_search`), whereas full `CliRunner.invoke(app, ["search", ...])` including Rich/Typer dispatch measured `84.76 ms` in the pytest subprocess probe (`77.28 ms` in standalone measurement). Accordingly, the hard `<50ms` assertion remains on `search_fts(...)` while the subprocess probe enforces `sys.modules` lazy-import isolation and logs `elapsed_ms`.
- Offline `ogr chat` and `ogr sync --dry-run` tests never create `~/.ogr_chat_history` in the real home directory or create a workspace `data/` directory.
- The full 72-test offline `pytest` suite passes in 5.29s with `INGEST_LLM_API_KEY` unset and `OLLAMA_HOST=http://127.0.0.1:1`.

## Evidence Summary

- `.venv/bin/ogr --help` exited 0 listing `ask`, `chat`, `sync`, `search`, and `stats`.
- `search_fts` measured `0.47 ms`; `CliRunner.invoke` measured `77.28 ms` (`84.76 ms` in subprocess probe) with zero heavy imports.
- `env -u INGEST_LLM_API_KEY OLLAMA_HOST=http://127.0.0.1:1 .venv/bin/pytest -v` passed all 72 tests in 5.29s.

## Artifact: `.venv/bin/ogr --help` output

**What it proves:** The top-level CLI exposes the complete Spec 01–03 command surface (`ask`, `chat`, `sync`, `search`, `stats`) with updated help text.

**Why it matters:** Confirms operators see all five commands and dry-run guidance from `ogr --help`.

**Command:**

```bash
.venv/bin/ogr --help
```

**Result summary:** Exited 0 and displayed the updated help text plus all five commands.

```text
 Usage: ogr [OPTIONS] COMMAND [ARGS]...                                         
                                                                                
 Off-Grid RAG CLI: query with `ogr "question"` (or `ogr ask`), start an         
 interactive multi-turn REPL (`ogr chat`), run instant FTS5 search (`ogr        
 search`), pull remote stores (`ogr sync --dry-run`), and inspect diagnostics   
 (`ogr stats`).                                                                 
                                                                                
╭─ Options ────────────────────────────────────────────────────────────────────╮
│ --install-completion          <bool>  Install completion for the current     │
│                                       shell.                                 │
│ --show-completion             <bool>  Show completion for the current shell, │
│                                       to copy it or customize the            │
│                                       installation.                          │
│ --help                -h      <bool>  Show this message and exit.            │
╰──────────────────────────────────────────────────────────────────────────────╯
╭─ Commands ───────────────────────────────────────────────────────────────────╮
│ ask     Synthesize an off-grid BLUF answer using LightRAG and local Ollama.  │
│ chat    Start an interactive multi-turn off-grid research REPL.              │
│ sync    Pull updated corpus databases from an rclone remote into local       │
│         OGR_DATA_DIR.                                                        │
│ search  Run an off-grid, zero-LLM SQLite FTS5 keyword search.                │
│ stats   Display corpus statistics, configured models, and Ollama             │
│         reachability.                                                        │
╰──────────────────────────────────────────────────────────────────────────────╯
```

## Artifact: `ogr search` FTS5 latency and lazy-import measurement

**What it proves:** `search_fts` stays `<1ms` (`0.47 ms`) and `ogr search` never imports `lightrag`, `ogr.rag`, `prompt_toolkit`, `ogr.chat`, or `ogr.sync`.

**Why it matters:** Documents the measured Rich/Typer `CliRunner` dispatch overhead (`77.28 ms`–`84.76 ms`) versus FTS5 query latency (`0.47 ms`) per Task 5.4 and Audit FLAG 2.

**Command:**

```bash
.venv/bin/python -c "..." # search_fts + CliRunner.invoke timing probe
```

**Result summary:** `search_fts` completed in `0.47 ms`, `CliRunner.invoke` completed in `77.28 ms` with exit code 0, and 1 hit was returned.

```text
search_fts_ms=0.47 cli_invoke_ms=77.28 exit_code=0 hits=1
```

## Artifact: Full offline `pytest` suite (`env -u INGEST_LLM_API_KEY OLLAMA_HOST=http://127.0.0.1:1`)

**What it proves:** All 72 unit, integration, routing, hygiene, and smoke tests pass offline with no cloud API keys, no Ollama daemon, no `rclone` remote, and no real-home or workspace `data/` pollution.

**Why it matters:** Confirms end-to-end regression safety across Specs 01, 02, and 03.

**Command:**

```bash
env -u INGEST_LLM_API_KEY OLLAMA_HOST=http://127.0.0.1:1 .venv/bin/pytest -v
```

**Result summary:** All 72 tests passed in 5.29s with exit code 0.

```text
============================= test session starts ==============================
platform linux -- Python 3.12.3, pytest-9.2.0, pluggy-1.7.0 -- /home/nick/git/ogr/.venv/bin/python3
cachedir: .pytest_cache
rootdir: /home/nick/git/ogr
configfile: pyproject.toml
testpaths: tests
plugins: anyio-4.16.0
collecting ... 
collected 72 items                                                             
...
tests/test_smoke.py::test_build_fts5_match_query_escapes_technical_terms_and_operators PASSED [ 76%]
tests/test_smoke.py::test_end_to_end_ingest_dedup_replacement_and_fast_search PASSED [ 77%]
tests/test_smoke.py::test_ogr_search_makes_zero_network_calls_and_does_not_import_lightrag PASSED [ 79%]
tests/test_smoke.py::test_cli_help_search_and_stats_offline PASSED       [ 80%]
tests/test_smoke.py::test_default_root_and_ask_routing_with_rich_markdown PASSED [ 81%]
tests/test_smoke.py::test_ask_cli_error_ergonomics_without_tracebacks PASSED [ 83%]
tests/test_smoke.py::test_mocked_lightrag_ingest_to_query_embedding_parity PASSED [ 84%]
tests/test_smoke.py::test_cli_routes_chat_sync_and_default_ask PASSED    [ 86%]
tests/test_smoke.py::test_chat_and_sync_do_not_pollute_real_home_or_workspace_data PASSED [ 87%]
tests/test_sync.py::test_build_rclone_argv_live_and_dry_run PASSED       [ 88%]
...
tests/test_sync.py::test_cli_sync_blank_remote_and_missing_rclone_exit_nonzero PASSED [100%]

============================== 72 passed in 5.29s ==============================
```

## Reviewer Conclusion

Task 5.0 is complete and verified: all five CLI commands route cleanly, `ogr search` stays fast and dependency-light, and the full 72-test offline suite passes.
