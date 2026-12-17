# Task 01 Proofs - `prompt-toolkit` Dependency and Bounded Multi-Turn `conversation_history`

## Task Summary

This task added `"prompt-toolkit>=3.0"` to `pyproject.toml` (leaving `requires-python >= 3.11`, optional `docling`, and `dev` pytest configuration unchanged) and extended `ogr/rag.py` with `MAX_HISTORY_TURN_PAIRS = 6`, `normalize_conversation_history`, and keyword-only `conversation_history` forwarding on `aquery_rag` and `query_rag`.

## What This Task Proves

- `prompt-toolkit>=3.0` (`3.0.53`) installs cleanly in `.venv` and imports with exit code 0.
- `normalize_conversation_history` validates `"user"`/`"assistant"` roles and `str` content, returns defensive copies, rejects invalid entries with `ValueError`, and bounds forwarded history to the most recent 6 turn pairs (12 messages).
- `aquery_rag` and `query_rag` preserve identical `QueryParam` construction for stateless callers (`conversation_history=None` or `[]`) and pass all existing off-grid isolation and smoke tests.

## Evidence Summary

- `.venv/bin/pip install -e ".[dev]"` and `.venv/bin/python -c "import prompt_toolkit; print(prompt_toolkit.__version__)"` exited 0 printing `3.0.53`.
- `git diff pyproject.toml` shows only `"prompt-toolkit>=3.0",` added under `[project].dependencies`.
- `.venv/bin/pytest tests/test_rag.py tests/test_smoke.py -v` passed all 19 tests in 2.83s offline.

## Artifact: `prompt-toolkit` installation and `pyproject.toml` diff

**What it proves:** `prompt-toolkit>=3.0` is declared in `[project].dependencies` and installed in `.venv` without altering Python version constraints or optional extras.

**Why it matters:** Establishes the interactive REPL dependency required by `ogr chat` while keeping `docling` optional.

**Command:**

```bash
.venv/bin/python -c "import prompt_toolkit; print(prompt_toolkit.__version__)"
git diff pyproject.toml
```

**Result summary:** `prompt_toolkit` `3.0.53` imported cleanly and only the single dependency line was added to `pyproject.toml`.

```text
3.0.53

diff --git a/pyproject.toml b/pyproject.toml
index 82efd85..0a11b62 100644
--- a/pyproject.toml
+++ b/pyproject.toml
@@ -19,6 +19,7 @@ dependencies = [
     "lightrag-hku>=1.0",
     "ollama>=0.4",
     "openai>=1.0",
+    "prompt-toolkit>=3.0",
 ]
 
 [project.optional-dependencies]
```

## Artifact: Offline `test_rag.py` and `test_smoke.py` pytest run

**What it proves:** Bounded multi-turn `conversation_history` normalization, truncation, validation, stateless `QueryParam` parity, off-grid isolation, and `ogr ask` routing all pass offline.

**Why it matters:** Ensures multi-turn context stays within `OLLAMA_NUM_CTX=16384` without breaking stateless `ogr ask` or introducing cloud dependencies.

**Command:**

```bash
.venv/bin/pytest tests/test_rag.py tests/test_smoke.py -v
```

**Result summary:** All 19 tests passed in 2.83s with exit code 0.

```text
============================= test session starts ==============================
platform linux -- Python 3.12.3, pytest-9.2.0, pluggy-1.7.0 -- /home/nick/git/ogr/.venv/bin/python3
cachedir: .pytest_cache
rootdir: /home/nick/git/ogr
configfile: pyproject.toml
plugins: anyio-4.16.0
collecting ... 
collected 19 items                                                             

tests/test_rag.py::test_build_query_llm_func_forwards_ollama_options_and_top_level_keep_alive[16384-0.1-5m-qwen3:8b] PASSED [  5%]
tests/test_rag.py::test_build_query_llm_func_forwards_ollama_options_and_top_level_keep_alive[32768-0.0-0-llama3.1:8b] PASSED [ 10%]
tests/test_rag.py::test_embedding_parity_between_ingest_and_query PASSED [ 15%]
tests/test_rag.py::test_query_rag_supports_all_valid_modes_and_lifecycle[local] PASSED [ 21%]
tests/test_rag.py::test_query_rag_supports_all_valid_modes_and_lifecycle[global] PASSED [ 26%]
tests/test_rag.py::test_query_rag_supports_all_valid_modes_and_lifecycle[hybrid] PASSED [ 31%]
tests/test_rag.py::test_query_rag_supports_all_valid_modes_and_lifecycle[naive] PASSED [ 36%]
tests/test_rag.py::test_query_rag_with_fts_injects_top_3_hits PASSED     [ 42%]
tests/test_rag.py::test_query_rag_error_handling_and_finalize_on_failure PASSED [ 47%]
tests/test_rag.py::test_ogr_rag_strict_off_grid_isolation PASSED         [ 52%]
tests/test_rag.py::test_normalize_conversation_history_validates_copies_and_truncates PASSED [ 57%]
tests/test_rag.py::test_query_rag_forwards_bounded_conversation_history_and_preserves_stateless_parity PASSED [ 63%]
tests/test_smoke.py::test_build_fts5_match_query_escapes_technical_terms_and_operators PASSED [ 68%]
tests/test_smoke.py::test_end_to_end_ingest_dedup_replacement_and_fast_search PASSED [ 73%]
tests/test_smoke.py::test_ogr_search_makes_zero_network_calls_and_does_not_import_lightrag PASSED [ 78%]
tests/test_smoke.py::test_cli_help_search_and_stats_offline PASSED       [ 84%]
tests/test_smoke.py::test_default_root_and_ask_routing_with_rich_markdown PASSED [ 89%]
tests/test_smoke.py::test_ask_cli_error_ergonomics_without_tracebacks PASSED [ 94%]
tests/test_smoke.py::test_mocked_lightrag_ingest_to_query_embedding_parity PASSED [100%]

============================== 19 passed in 2.83s ==============================
```

## Reviewer Conclusion

Task 1.0 is complete and verified: `prompt-toolkit` is installed and `ogr/rag.py` forwards bounded multi-turn `conversation_history` while preserving stateless `ogr ask` parity and strict off-grid isolation.
