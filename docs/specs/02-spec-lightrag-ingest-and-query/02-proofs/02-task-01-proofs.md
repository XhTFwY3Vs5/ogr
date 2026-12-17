# Task 01 Proofs - LightRAG Dependencies, Local Embedding Helper, and On-Grid LightRAG Indexer

## Task Summary

This task added `lightrag-hku>=1.0`, `ollama>=0.4`, and `openai>=1.0` to `pyproject.toml`, implemented the shared 768-dimensional local Ollama embedding factory in `ogr/embeddings.py`, implemented the on-grid LightRAG indexer in `ingest/rag_index.py`, and verified all behaviors offline in `tests/test_rag_index.py`.

## What This Task Proves

- `pyproject.toml` declares `lightrag-hku`, `ollama`, and `openai` while preserving `requires-python = ">=3.11"` and optional `docling`, and `.venv/bin/pip install -e ".[dev]"` installs cleanly.
- `ogr/embeddings.py` builds a LightRAG `EmbeddingFunc` (`embedding_dim=768`, `max_token_size=8192`, `keep_alive` forwarded) backed strictly by local Ollama with zero cloud embedding references.
- `ingest/rag_index.py` routes entity extraction to `INGEST_LLM_*`, initializes and finalizes LightRAG storages cleanly, preserves YAML frontmatter provenance and deterministic `doc_id`s, deletes superseded `doc_id`s, isolates per-file errors, and redacts API keys/tokens from error logs.

## Evidence Summary

- `git diff pyproject.toml` confirms only the three required runtime dependencies were added while `requires-python = ">=3.11"` and optional `docling` remained intact; `.venv/bin/pip install -e ".[dev]"` exited with code 0 (`lightrag-hku-1.5.8`, `ollama-0.6.5`, `openai-3.72.0`).
- `.venv/bin/pytest tests/test_rag_index.py -v` passed all 3 offline tests in 1.44s.
- `.venv/bin/pytest -v` passed all 22 repository tests in 2.90s with zero regressions.

## Artifact: `pyproject.toml` dependency diff and editable install

**What it proves:** LightRAG, Ollama, and OpenAI-compatible client dependencies are declared without breaking Python `>=3.11` or the optional `docling` extra.

**Why it matters:** Establishes the runtime dependency baseline for both on-grid indexing and off-grid querying.

**Command:**

```bash
git diff pyproject.toml
```

**Result summary:** `pyproject.toml` adds `lightrag-hku>=1.0`, `ollama>=0.4`, and `openai>=1.0` to `project.dependencies`, and `.venv/bin/pip install -e ".[dev]"` completed with exit code 0.

```diff
diff --git a/pyproject.toml b/pyproject.toml
index ed013db..82efd85 100644
--- a/pyproject.toml
+++ b/pyproject.toml
@@ -16,6 +16,9 @@ dependencies = [
     "beautifulsoup4>=4.12",
     "markdownify>=0.13",
     "python-docx>=1.1",
+    "lightrag-hku>=1.0",
+    "ollama>=0.4",
+    "openai>=1.0",
 ]
 
 [project.optional-dependencies]
```

## Artifact: Offline unit tests for `ogr/embeddings.py` and `ingest/rag_index.py`

**What it proves:** Embedding parity (`768`-dim, `max_token_size=8192`, `keep_alive`), `INGEST_LLM_*` forwarding, storage lifecycle (`initialize_storages`, `initialize_pipeline_status`, `finalize_storages`), YAML frontmatter provenance, superseded `doc_id` deletion, per-file fault isolation, and secret redaction all work offline.

**Why it matters:** Verifies the on-grid LightRAG ingestion contract deterministically without live cloud API keys or a running Ollama daemon.

**Command:**

```bash
.venv/bin/pytest tests/test_rag_index.py -v
```

**Result summary:** All 3 tests in `tests/test_rag_index.py` passed with exit code 0.

```text
============================= test session starts ==============================
platform linux -- Python 3.12.3, pytest-9.2.0, pluggy-1.7.0 -- /home/nick/git/ogr/.venv/bin/python3
cachedir: .pytest_cache
rootdir: /home/nick/git/ogr
configfile: pyproject.toml
plugins: anyio-4.16.0
collecting ... 
collecting 3 items                                                             

tests/test_rag_index.py::test_local_embedding_func_contract_and_zero_cloud_deps PASSED [ 33%]
tests/test_rag_index.py::test_build_ingest_llm_func_forwards_openai_compat_config PASSED [ 66%]
tests/test_rag_index.py::test_ingest_documents_lifecycle_provenance_superseded_and_fault_isolation PASSED [100%]

============================== 3 passed in 1.44s ===============================
```

## Reviewer Conclusion

Task 1.0 is complete and verified: dependencies are installed, the shared 768-dim local Ollama embedding helper and on-grid LightRAG indexer are implemented with full fault isolation and secret sanitization, and all 22 repository tests pass offline.
