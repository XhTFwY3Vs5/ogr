# 02-spec-lightrag-ingest-and-query.md

## Introduction/Overview

`ogr` (Off-Grid RAG) pairs instant exact keyword lookup (SQLite FTS5, delivered in Spec `01-spec-core-ingest-and-fts`) with knowledge-graph-backed cross-topic synthesis via LightRAG. This second specification (`02-spec-lightrag-ingest-and-query`) delivers the split-pipeline LightRAG engine: on-grid entity/relationship extraction using an OpenAI-compatible cloud LLM paired with local Ollama `nomic-embed-text` embeddings, 100% off-grid local querying via Ollama with strict military-brief BLUF and citation prompting, and the one-off CLI query interface (`ogr "question"` and `ogr ask "question"`).

Delivering this slice unlocks cross-domain technical synthesis (e.g., combining solar aspect, altitude, and thermal mass data across documents) completely off-grid on a CPU-bound 16GB RAM laptop while guaranteeing identical 768-dimensional local vector embeddings across on-grid ingestion and off-grid querying.

## Goals

- Implement on-grid LightRAG ingestion (`ingest/rag_index.py`) using an OpenAI-compatible cloud LLM for entity/relationship extraction and local Ollama `nomic-embed-text` (768-dim, `max_token_size=8192`) for embeddings, persisting file-based indexes to `data/lightrag_store/`.
- Wire LightRAG ingestion into the batch runner (`ingest/run_ingest.py`) with per-file fault isolation, superseded document cleanup when an existing `(source_file, category)` file is updated, and a `--fts-only` escape hatch for offline or FTS-only runs.
- Implement the 100% off-grid LightRAG query engine (`ogr/rag.py`) and military-brief BLUF + inline citation system prompt (`ogr/prompts.py`), enforcing mandatory Ollama options (`num_ctx`, `temperature`, `keep_alive`), embedding parity (`nomic-embed-text`), query modes (`local|global|hybrid|naive`), and optional FTS5 context augmentation (`--with-fts`).
- Expose stateless one-off querying via both `ogr "question"` (default root command) and `ogr ask "question"`, rendering formatted Rich Markdown while preserving existing `ogr search`, `ogr stats`, and `ogr --help` behavior.
- Verify the full LightRAG ingest, off-grid query, prompting, FTS5 augmentation, and CLI routing flows through an offline automated test suite using deterministic mocks (requiring no live cloud API keys or running Ollama server).

## User Stories

- **As an off-grid researcher preparing my corpus on-grid**, I want `python -m ingest.run_ingest` to extract entities and relationships via a fast cloud OpenAI-compatible LLM while embedding chunks with local Ollama `nomic-embed-text` so that heavy graph construction finishes quickly on-grid and syncs cleanly to my off-grid laptop with identical vector spaces.
- **As a field operator running off-grid**, I want to ask complex cross-topic questions directly via `ogr "question"` (or `ogr ask "question"`) with configurable retrieval modes (`--mode`) and optional verbatim FTS5 grounding (`--with-fts`) so that I receive concise BLUF answers with inline source citations and explicit uncertainty disclosures instead of hallucinations.
- **As a system maintainer**, I want a malformed document or unreachable cloud/Ollama endpoint to produce clear, actionable errors without corrupting previously ingested documents or breaking offline `ogr search` and `ogr stats` workflows.

## Demoable Units of Work

### Unit 1: Dependencies, On-Grid LightRAG Ingestion, & Batch Runner Integration

**Purpose:** Install and wire `lightrag-hku` and `ollama` dependencies, implement `ingest/rag_index.py` for cloud-LLM + local-embedding LightRAG ingestion, and integrate it cleanly into `ingest/run_ingest.py`.

**Functional Requirements:**
- The system shall add `lightrag-hku` and `ollama` (plus any required OpenAI-compatible client dependency if not pulled transitively by `lightrag-hku`) to `pyproject.toml` dependencies while preserving Python `>=3.11` compatibility and keeping `docling` optional.
- The system shall implement `ingest/rag_index.py` providing a LightRAG instance configured with:
  - Working directory `settings.lightrag_store_dir` (`data/lightrag_store/`).
  - Entity/relationship extraction LLM calling the OpenAI-compatible async endpoint configured by `INGEST_LLM_BASE_URL`, `INGEST_LLM_API_KEY`, and `INGEST_LLM_MODEL`.
  - Local Ollama embedding function using `settings.embed_model` (default `nomic-embed-text`, `embedding_dim=768`, `max_token_size=8192`) against `settings.ollama_host` with `keep_alive` forwarded from `settings.ollama_keep_alive`. Never call a cloud embedding API.
- The system shall explicitly initialize LightRAG storage backends (`initialize_storages()` and pipeline status initialization as required by `lightrag-hku`) before inserting documents and finalize storages cleanly on teardown.
- The system shall expose `async def ingest_documents(paths: list[Path], ...)` in `ingest/rag_index.py` that reads each normalized Markdown file (preserving its YAML frontmatter metadata header so extracted entities retain `source_file`, `doc_id`, and `category` provenance) and inserts it into LightRAG using deterministic document IDs derived from `doc_id`.
- The system shall log clear per-file errors inside `ingest_documents` and continue processing remaining files so one malformed document or transient extraction error does not abort a batch run, returning a structured per-batch result (ingested/failed counts and error details).
- The system shall support deleting superseded LightRAG document entries (via LightRAG document deletion by `doc_id`) when an updated version of an existing `(source_file, category)` replaces an older `doc_id`, consistent with the Spec `01` version-replacement policy.
- The system shall update `ingest/run_ingest.py` to:
  - Run LightRAG ingestion on newly normalized/updated documents after FTS5 indexing when RAG ingestion is enabled (default for CLI runs), passing any superseded `doc_id`s for cleanup before inserting replacements.
  - Validate that `INGEST_LLM_API_KEY` is configured before attempting cloud LightRAG extraction, logging or reporting a clear actionable message if missing rather than raising an opaque stack trace.
  - Support a `--fts-only` CLI flag (and corresponding `include_rag: bool` parameter on `run_ingest`) so users and offline tests can run FTS5-only ingestion without cloud keys or Ollama.
  - Preserve idempotent SHA-256 deduplication so unchanged files are not re-sent to the cloud extraction LLM or re-embedded.

**Proof Artifacts:**
- Test: Automated tests for `ingest/rag_index.py` pass offline using mocked OpenAI-compatible LLM and mocked local Ollama embedding clients, demonstrating `INGEST_LLM_*` configuration, local 768-dim `nomic-embed-text` embedding parity, YAML frontmatter provenance preservation, superseded `doc_id` deletion, and per-file error isolation.
- Test: Automated tests for `ingest/run_ingest.py` pass offline, demonstrating default FTS5 + LightRAG orchestration (with mocked RAG), `--fts-only` execution with zero network calls, and SHA-256 skip behavior preventing redundant cloud LLM calls.
- CLI: `python -m ingest.run_ingest --help` displays `--fts-only` and exits with code 0.

### Unit 2: Off-Grid LightRAG Query Engine & BLUF Citation Prompting

**Purpose:** Deliver the 100% off-grid synthesis engine (`ogr/rag.py`) and military-brief system prompt (`ogr/prompts.py`) with strict Ollama runtime option enforcement, mode selection, and optional FTS5 verbatim context grounding.

**Functional Requirements:**
- The system shall implement `ogr/prompts.py` defining the off-grid synthesis prompt instructions enforcing:
  - Bottom Line Up Front (BLUF) in 1–2 concise sentences leading every answer.
  - Bulleted technical specifics, concrete numbers, and trade-offs following the BLUF.
  - Inline citations referencing `source_file` (and `section_header` / `category` when available in retrieved context) for factual claims.
  - Explicit refusal/uncertainty statement `"Insufficient data in local database"` rather than guessing when retrieved context does not support an answer.
- The system shall implement `ogr/rag.py` providing a LightRAG query wrapper configured exclusively for local off-grid execution:
  - Local query LLM using `settings.query_llm_model` (default `qwen3:8b`) against `settings.ollama_host`.
  - Local embedding model using `settings.embed_model` (default `nomic-embed-text`, `embedding_dim=768`, `max_token_size=8192`) against `settings.ollama_host` — identical to `ingest/rag_index.py`.
  - Mandatory Ollama request options forwarded on every query LLM call: `options.num_ctx = settings.ollama_num_ctx` (default `16384`), `options.temperature = settings.ollama_temp` (default `0.1`), and top-level `keep_alive = settings.ollama_keep_alive` (default `"5m"`, supporting `"0"` to unload immediately for RAM/battery savings).
  - Working directory `settings.lightrag_store_dir` (`data/lightrag_store/`), initializing and finalizing storages cleanly per query lifecycle.
- The system shall support LightRAG query modes `local`, `global`, `hybrid`, and `naive` (defaulting to `hybrid`), validating invalid mode names with a clear error message.
- The system shall support an optional `with_fts: bool = False` flag on the query helper that retrieves the top-3 BM25 hits from `ogr/fts.py` (`search_fts(..., limit=3)`) and appends them as a clearly labeled verbatim reference context block (including `source_file`, `category`, `section_header`, and snippet) alongside the LightRAG prompt instructions.
- The system shall guarantee `ogr/rag.py` never reads or invokes `INGEST_LLM_BASE_URL` or `INGEST_LLM_API_KEY` and performs zero cloud API calls.
- The system shall expose clean async (`aquery_rag(...)`) and synchronous (`query_rag(...)`) entry points reusable by both Spec `02` one-off queries and Spec `03` interactive chat sessions.

**Proof Artifacts:**
- Test: Automated prompt tests verify `ogr/prompts.py` includes BLUF formatting directives, inline citation requirements (`source_file`, section/category), and the exact `"Insufficient data in local database"` fallback rule.
- Test: Automated tests for `ogr/rag.py` pass offline with mocked LightRAG/Ollama clients, proving that `num_ctx`, `temperature`, `keep_alive`, `query_llm_model`, `embed_model` (768-dim), and `--mode` values are forwarded accurately, `--with-fts` injects top-3 FTS5 hits into prompt context, and zero cloud ingestion credentials or URLs are referenced.

### Unit 3: Default & `ask` CLI Query Commands, Enhanced `ogr stats`, & Offline Smoke Suite

**Purpose:** Expose one-off off-grid querying through `ogr "question"` and `ogr ask "question"` with Rich Markdown rendering, surface LightRAG store diagnostics in `ogr stats`, and verify end-to-end behavior offline.

**Functional Requirements:**
- The system shall update `ogr/cli.py` to support both:
  - `ogr ask "question" [--mode hybrid|local|global|naive] [--with-fts]`
  - Default root invocation `ogr "question" [--mode hybrid|local|global|naive] [--with-fts]` routed transparently to `ask` via a custom `TyperGroup` subclass without breaking `ogr --help`, `ogr ask --help`, `ogr search`, or `ogr stats`.
- The system shall render query answers to the terminal using `rich.markdown.Markdown`, and handle blank queries, missing/uninitialized `data/lightrag_store/`, unreachable local Ollama daemon, or invalid `--mode` values with concise, actionable user-facing messages and clean exit codes (non-zero for invalid usage/runtime failures, no raw Python tracebacks).
- The system shall keep `ogr search` 100% zero-LLM and zero-network (never importing or invoking Ollama or LightRAG when running `ogr search`).
- The system shall extend `ogr stats` to include LightRAG store presence and on-disk size (`data/lightrag_store/`) alongside all existing Spec `01` metrics (`Indexed documents`, `FTS5 chunks`, `FTS5 DB path`, `FTS5 DB size`, `Data directory size`, `EMBED_MODEL`, `QUERY_LLM_MODEL`, `OLLAMA_HOST`, `Ollama reachability`) while remaining completely non-crashing offline.
- The system shall expand `tests/test_smoke.py` (and focused unit test modules under `tests/`) to verify end-to-end CLI routing (`ogr "question"`, `ogr ask "question"`, `ogr search`, `ogr stats`, `ogr --help`), `--mode` and `--with-fts` flags, offline error handling when Ollama or `data/lightrag_store/` is absent, and mocked LightRAG ingest-to-query parity without requiring live cloud API keys or a running Ollama service.

**Proof Artifacts:**
- CLI: `ogr --help` exits with code 0 and lists `ask`, `search`, and `stats` (plus default query usage note).
- CLI: `ogr "What solar aspect is best at 4,000 ft MSL?" --mode hybrid --with-fts` and `ogr ask "..."` execute through the same handler and print formatted Markdown output (verified via mocked `query_rag` / Ollama).
- CLI: `ogr "test question"` with Ollama unreachable or `data/lightrag_store/` missing exits cleanly with an actionable message instead of a traceback.
- CLI: `ogr stats` displays LightRAG store status/size along with all existing metrics offline.
- Test: `pytest` passes all unit and smoke tests with exit code 0 in an offline environment with no cloud API keys and no running Ollama server.

## Non-Goals (Out of Scope)

1. **Interactive Multi-Turn Chat REPL (`ogr chat`)**: Persistent `prompt-toolkit` history and slash commands (`/save`, `/search`, `/mode`, `/clear`, `/exit`) are deferred to Spec `03-spec-interactive-chat-and-sync`.
2. **Remote Database Synchronization (`ogr sync`)**: `rclone` sync execution and `--dry-run` preview are deferred to Spec `03-spec-interactive-chat-and-sync`.
3. **GUI, Web UI, or Daemon Server**: `ogr` remains strictly a CLI tool; no LightRAG HTTP server or web interface will be exposed.
4. **Cloud Embedding APIs**: Cloud embedding providers (e.g., OpenAI `text-embedding-3-*`) are explicitly forbidden to preserve strict vector-space parity with local Ollama `nomic-embed-text`.
5. **Live Cloud / Live Ollama CI Requirements**: Automated verification must run deterministically offline using mocks/fakes; live cloud API keys or downloaded multi-gigabyte Ollama weights are not required to pass `pytest`.

## Design Considerations

- **Rapid-scannability Markdown output:** `ogr "question"` and `ogr ask` must render answers with `rich.markdown.Markdown` so BLUF lead paragraphs, bulleted technical specs, tables, and inline `[source_file]` citations remain easy to scan on standard terminal widths.
- **Zero-friction default command ergonomics:** Operators should be able to type `ogr "How do I treat hypothermia?"` directly without remembering a subcommand, while explicit `ogr ask`, `ogr search`, `ogr stats`, and `ogr --help` continue working predictably.
- **Clear failure ergonomics off-grid:** If Ollama is stopped, the configured model is not pulled, or `data/lightrag_store/` has not been populated/synced yet, the CLI must state the exact cause and recovery command (e.g., start Ollama, pull model, or run ingest/sync) without dumping raw stack traces.

## Repository Standards

Follow the standards established in Spec `01-spec-core-ingest-and-fts`:

- **Python & packaging:** Python `>=3.11`, PEP 621 `pyproject.toml`, clean separation between on-grid `ingest/` and off-grid `ogr/`.
- **Typing & structure:** `from __future__ import annotations`, frozen dataclasses for structured results/settings, explicit type annotations, deterministic `pathlib.Path` handling, and lazy/scoped imports so `ogr search` stays fast (`<50ms`) and never loads heavy RAG modules unnecessarily.
- **Configuration discipline:** All runtime paths, model names, hosts, and Ollama options flow from `ogr.config.Settings` (`load_settings()`), never hardcoded globals or mutated `os.environ`.
- **Testing:** `pytest` under `tests/` using `tmp_path` and `monkeypatch`, running 100% offline with zero network calls and no mutations to workspace `data/` or `inbox/`.
- **Git & hygiene:** Never commit `.env`, API keys, or `data/` artifacts.

## Technical Considerations

- **LightRAG lifecycle management (`lightrag-hku` current best practice):** Current `lightrag-hku` releases require explicit async storage initialization (`await rag.initialize_storages()` and, where provided by the installed version, `await initialize_pipeline_status()`) prior to `ainsert()`/`aquery()`, followed by `await rag.finalize_storages()` in a `try`/`finally` block. Failing to call these causes runtime storage errors.
- **Embedding parity & Ollama option forwarding (current best practice):**
  - Wrap local embeddings via `EmbeddingFunc(embedding_dim=768, max_token_size=8192, func=...)` calling local Ollama `embed` against `settings.ollama_host` with `settings.embed_model` (`nomic-embed-text`) and `keep_alive=settings.ollama_keep_alive`. Share a single embedding factory helper (or identical configuration contract) between `ingest/rag_index.py` and `ogr/rag.py` so ingestion and querying can never drift.
  - Because Ollama's HTTP/Python API places `num_ctx` and `temperature` inside the `options` dictionary while `keep_alive` is a top-level request parameter on `ollama.AsyncClient(host=...).chat(...)`, implementing a thin async wrapper around `ollama.AsyncClient` for the query LLM guarantees that `num_ctx`, `temperature`, `keep_alive`, and `host` are forwarded reliably across `lightrag-hku` versions without silently dropping `keep_alive`.
- **Context window (`OLLAMA_NUM_CTX=16384`) deliberate hardware sizing:** General LightRAG guidance often recommends `num_ctx=32768`, which can exhaust RAM on CPU-only 16GB off-grid laptops. This repository intentionally defaults `OLLAMA_NUM_CTX` to `16384` (per `off-grid-rag.md` and `ogr/config.py`) while remaining user-configurable via `.env` for higher-RAM machines.
- **OpenAI-compatible cloud extraction LLM:** `ingest/rag_index.py` should configure an async OpenAI-compatible completion function targeting `settings.ingest_llm_base_url`, `settings.ingest_llm_api_key`, and `settings.ingest_llm_model` (using `lightrag.llm.openai.openai_complete_if_cache` or an async `openai.AsyncOpenAI` wrapper compatible with LightRAG's LLM callback signature), supporting providers such as DeepSeek, Gemini OpenAI-compat, and OpenRouter without provider-specific lock-in.
- **Typer default command routing (current best practice):** Subclass `typer.core.TyperGroup` in `ogr/cli.py` to detect when CLI arguments do not match a registered subcommand (`ask`, `search`, `stats`) and do not request top-level help (`--help`/`-h`), transparently prepending `"ask"` so both `ogr "question" --with-fts` and `ogr ask "question" --with-fts` invoke the same command while keeping `ogr --help` and subcommands intact.
- **Fast startup for `ogr search`:** Import `ogr.rag` lazily inside the `ask` command handler (not at top-level of `ogr/cli.py`) so importing `lightrag` never slows down `<50ms` `ogr search` runs or triggers unnecessary dependencies offline.
- **Superseded document tracking:** `ingest/fts_index.py` already detects and replaces older `doc_id`s for `(source_file, category)`. Extending `IndexResult` (e.g., adding `removed_doc_ids: list[str]`) allows `ingest/run_ingest.py` to pass superseded `doc_id`s cleanly to `ingest/rag_index.py` for LightRAG graph/chunk cleanup (`adelete_by_doc_id`).

## Security Considerations

- **Strict credential boundary:** `INGEST_LLM_API_KEY` is used exclusively inside on-grid `ingest/` modules and must never be read, logged, or transmitted by off-grid `ogr/` modules.
- **Zero-secret logging & proof artifacts:** Error logs, CLI output, test fixtures, and proof artifacts must never print `INGEST_LLM_API_KEY` or full authorization headers.
- **Strict off-grid network isolation:** `ogr ask` / `ogr "question"` may only communicate with the configured local `OLLAMA_HOST` (`http://localhost:11434` by default) and must never initiate external/cloud HTTP requests. `ogr search` must continue making zero network calls of any kind.
- **Prompt-injection resilience:** Retrieved FTS5 snippets and document text injected via `--with-fts` or LightRAG context should be clearly delimited as untrusted reference data beneath system instructions enforcing grounded, cited answers.

## Success Metrics

1. **Embedding parity:** Both `ingest/rag_index.py` and `ogr/rag.py` use the exact same local Ollama model (`EMBED_MODEL`, default `nomic-embed-text`), `embedding_dim=768`, and `max_token_size=8192`, verified by automated tests.
2. **Mandatory Ollama option compliance:** 100% of off-grid query LLM invocations pass `num_ctx=OLLAMA_NUM_CTX`, `temperature=OLLAMA_TEMP`, and `keep_alive=OLLAMA_KEEP_ALIVE` to local Ollama.
3. **Fault-isolated batch ingestion:** A failing document during LightRAG ingestion logs a per-file error while remaining valid documents complete ingestion cleanly.
4. **CLI compatibility & speed:** `ogr "question"` and `ogr ask "question"` route identically, `ogr search` remains `<50ms` with zero network/LLM calls, and `ogr stats` runs cleanly offline.
5. **100% offline automated test pass rate:** `pytest` passes all new and existing tests offline with exit code 0, zero cloud API keys, and no running Ollama server.

## Open Questions

1. **Buffered vs. streaming terminal rendering for `ogr "question"` / `ogr ask`:** This spec assumes buffered Rich Markdown rendering (`rich.markdown.Markdown`) once `aquery()` finishes so headings, bullet lists, tables, and inline citations render cleanly without flicker. Confirm whether buffered rendering is preferred or if incremental streaming output should be added.
2. **LightRAG extraction concurrency defaults:** This spec assumes conservative built-in concurrency defaults for on-grid extraction so free-tier cloud APIs and local Ollama embeddings do not throttle. Confirm whether dedicated `.env` overrides (e.g., `INGEST_LLM_MAX_ASYNC`) are needed now or can be deferred.
3. **Graph counts in `ogr stats`:** This spec adds `data/lightrag_store/` presence and disk size to `ogr stats` to keep diagnostics instant. Confirm whether parsing GraphML for entity/edge counts is desired in `ogr stats` or if store presence and disk size are sufficient.
