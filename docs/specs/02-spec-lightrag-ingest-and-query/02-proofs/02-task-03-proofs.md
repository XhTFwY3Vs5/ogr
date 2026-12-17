# Task 03 Proofs - Military-Brief BLUF Prompting and Off-Grid LightRAG Query Engine

## Task Summary

This task implemented the military-brief BLUF + inline citation system prompt and FTS5 reference context formatter in `ogr/prompts.py`, implemented the 100% off-grid LightRAG query engine in `ogr/rag.py`, and verified all behaviors offline in `tests/test_prompts.py` and `tests/test_rag.py`.

## What This Task Proves

- `ogr/prompts.py` enforces 1-2 sentence BLUF leads, bulleted technical specifics/trade-offs, inline `source_file`/`section_header`/`category` citations, exact `"Insufficient data in local database"` fallback wording, and `<verbatim_fts5_reference_context>` untrusted-data boundaries.
- `ogr/rag.py` forwards `QUERY_LLM_MODEL`, `OLLAMA_HOST`, `options.num_ctx`, `options.temperature`, and top-level `keep_alive` (including `"0"`) to local Ollama, shares the exact 768-dim `nomic-embed-text` (`max_token_size=8192`) embedding contract with `ingest/rag_index.py`, validates `local|global|hybrid|naive` modes, injects top-3 FTS5 hits when `with_fts=True`, initializes and finalizes storages cleanly, and never references cloud credentials or endpoints.

## Evidence Summary

- `.venv/bin/pytest tests/test_prompts.py tests/test_rag.py -v` passed all 13 offline tests in 6.51s.
- `.venv/bin/pytest -v` passed all 42 repository tests in 4.10s.

## Artifact: Prompting and off-grid LightRAG query engine tests

**What it proves:** Both `ogr/prompts.py` and `ogr/rag.py` satisfy all Spec 02 Unit 2 functional and security requirements offline using mocked Ollama and LightRAG clients.

**Why it matters:** Guarantees strict off-grid isolation, Ollama option forwarding, embedding parity, and prompt-injection resilience before wiring CLI commands.

**Command:**

```bash
.venv/bin/pytest tests/test_prompts.py tests/test_rag.py -v
```

**Result summary:** All 13 tests across `tests/test_prompts.py` and `tests/test_rag.py` passed with exit code 0.

```text
============================= test session starts ==============================
platform linux -- Python 3.12.3, pytest-9.2.0, pluggy-1.7.0 -- /home/nick/git/ogr/.venv/bin/python3
cachedir: .pytest_cache
rootdir: /home/nick/git/ogr
configfile: pyproject.toml
plugins: anyio-4.16.0
collecting ... 
collecting 13 items                                                            

tests/test_prompts.py::test_system_prompt_contains_bluf_citations_and_insufficient_data_rule PASSED [  7%]
tests/test_prompts.py::test_build_query_instructions_without_fts_returns_system_prompt PASSED [ 15%]
tests/test_prompts.py::test_build_query_instructions_appends_delimited_untrusted_fts_context PASSED [ 23%]
tests/test_rag.py::test_build_query_llm_func_forwards_ollama_options_and_top_level_keep_alive[16384-0.1-5m-qwen3:8b] PASSED [ 30%]
tests/test_rag.py::test_build_query_llm_func_forwards_ollama_options_and_top_level_keep_alive[32768-0.0-0-llama3.1:8b] PASSED [ 38%]
tests/test_rag.py::test_embedding_parity_between_ingest_and_query PASSED [ 46%]
tests/test_rag.py::test_query_rag_supports_all_valid_modes_and_lifecycle[local] PASSED [ 53%]
tests/test_rag.py::test_query_rag_supports_all_valid_modes_and_lifecycle[global] PASSED [ 61%]
tests/test_rag.py::test_query_rag_supports_all_valid_modes_and_lifecycle[hybrid] PASSED [ 69%]
tests/test_rag.py::test_query_rag_supports_all_valid_modes_and_lifecycle[naive] PASSED [ 76%]
tests/test_rag.py::test_query_rag_with_fts_injects_top_3_hits PASSED     [ 84%]
tests/test_rag.py::test_query_rag_error_handling_and_finalize_on_failure PASSED [ 92%]
tests/test_rag.py::test_ogr_rag_strict_off_grid_isolation PASSED         [100%]

============================== 13 passed in 6.51s ==============================
```

## Reviewer Conclusion

Task 3.0 is complete and verified: BLUF citation prompting and the 100% off-grid LightRAG query engine are implemented, isolated from cloud credentials, and covered by 13 passing unit tests (42 total repository tests passing).
