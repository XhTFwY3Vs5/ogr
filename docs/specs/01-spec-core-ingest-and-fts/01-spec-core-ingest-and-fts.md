# 01-spec-core-ingest-and-fts.md

## Introduction/Overview

`ogr` (Off-Grid RAG) is a CLI-only off-grid research and decision-support system built around a split pipeline: on-grid document ingestion and 100% off-grid local querying. This first specification (`01-spec-core-ingest-and-fts`) establishes the Python project foundation, shared configuration, multi-format document normalization with SHA-256 deduplication, SQLite FTS5 chunk indexing, and the zero-LLM off-grid keyword search and diagnostics CLI (`ogr search` and baseline `ogr stats`).

Delivering this slice first provides an immediately usable, zero-hallucination exact lookup engine for technical references (dosages, R-values, wiring gauges, tables) while building the normalized Markdown corpus and SQLite database that subsequent specs (`02-spec-lightrag-ingest-and-query` and `03-spec-interactive-chat-and-sync`) will extend.

## Goals

- Establish a clean, installable Python `>=3.11` package layout (`ogr/` and `ingest/`) with centralized `.env`-backed configuration and the `ogr` CLI entry point.
- Normalize `.txt`, `.md`, `.pdf`, `.html`/`.htm`, and `.docx` documents from `inbox/` into UTF-8 Markdown files with standardized provenance metadata in `data/sources/`, deduplicated by file SHA-256 hash.
- Index normalized documents into a local SQLite FTS5 database (`data/fts.db`) using header-aware chunking and the `porter unicode61` tokenizer for BM25-ranked keyword retrieval.
- Provide instant (`<50ms`), 100% off-grid, zero-LLM exact keyword search via `ogr search` and corpus/environment diagnostics via `ogr stats`.
- Verify deduplication, normalization, FTS5 retrieval, and CLI output through an automated offline test suite requiring no live cloud API keys or running Ollama daemon.

## User Stories

- **As an off-grid researcher**, I want to drop heterogeneous reference files (PDF, HTML, DOCX, Markdown, TXT) organized in topic subfolders into an `inbox/` directory so that they are normalized into clean Markdown with preserved headers, tables, and source metadata without re-processing unchanged files.
- **As a field operator**, I want to run instant exact keyword searches (`ogr search`) with optional category filtering and result limits so that I can verify exact numbers, dosages, or specifications in under 50ms with zero LLM latency or hallucination risk.
- **As a system maintainer**, I want to run `ogr stats` to inspect indexed document counts, FTS5 chunk counts, database disk footprint, configured Ollama models, and Ollama reachability so that I can verify local readiness before going off-grid.

## Demoable Units of Work

### Unit 1: Project Scaffold & Shared Configuration

**Purpose:** Establish the installable Python repository structure, runtime data boundaries, environment template, and typed configuration module shared by both `ingest` and `ogr`.

**Functional Requirements:**
- The system shall define `pyproject.toml` targeting Python `>=3.11` with packages `ogr` and `ingest`, registering the CLI entry point `ogr = "ogr.cli:app"`.
- The system shall declare core CLI and parsing dependencies (`typer`, `rich`, `python-dotenv`, `pymupdf4llm`, `beautifulsoup4`, `markdownify`, `python-docx`) and keep `docling` as an optional extra dependency group so base installation avoids heavy bloat.
- The system shall provide `.env.example` containing all documented configuration keys (`OGR_DATA_DIR`, `OGR_INBOX_DIR`, `OLLAMA_HOST`, `EMBED_MODEL`, `QUERY_LLM_MODEL`, `OLLAMA_NUM_CTX`, `OLLAMA_TEMP`, `OLLAMA_KEEP_ALIVE`, `INGEST_LLM_BASE_URL`, `INGEST_LLM_API_KEY`, `INGEST_LLM_MODEL`, `RCLONE_REMOTE`) with valid plain-text placeholder URLs and values.
- The system shall provide `.gitignore` excluding `data/`, `.env`, Python build/cache artifacts, and virtual environments so synced corpora and API keys are not committed.
- The system shall implement `ogr/config.py` to load settings from `.env` and environment variables with documented defaults (e.g., `OGR_DATA_DIR=./data`, `OGR_INBOX_DIR=./inbox`, `OLLAMA_HOST=http://localhost:11434`, `EMBED_MODEL=nomic-embed-text`, `QUERY_LLM_MODEL=qwen3:8b`, `OLLAMA_NUM_CTX=16384`, `OLLAMA_TEMP=0.1`, `OLLAMA_KEEP_ALIVE=5m`) and derive paths for `data/fts.db`, `data/sources/`, and `data/lightrag_store/`.

**Proof Artifacts:**
- CLI: `ogr --help` exits with code 0 and lists available subcommands (`search`, `stats`), demonstrating package installation and CLI entry point wiring.
- Test: Automated configuration tests pass, demonstrating `.env`/environment override precedence, type parsing, and derived path resolution.

### Unit 2: Multi-Format Document Normalization & SQLite FTS5 Indexing Pipeline

**Purpose:** Convert raw documents placed in `inbox/` into provenance-tagged Markdown copies and index them into SQLite FTS5 with SHA-256 deduplication and fault-tolerant batch execution.

**Functional Requirements:**
- The system shall implement `ingest/parser.py` to convert `.txt`, `.md`, `.pdf`, `.html`, `.htm`, and `.docx` files into clean UTF-8 Markdown, preserving headings and tables where supported by each format (`pymupdf4llm` for PDF, `beautifulsoup4` + `markdownify` for HTML, `python-docx` for DOCX).
- The system shall compute the SHA-256 digest of each raw input file, derive `doc_id` from a deterministic SHA-256 prefix (first 12 hex characters), sanitize the filename for safe filesystem storage, and write normalized output to `data/sources/<doc_id>_<sanitized_name>.md`.
- The system shall infer `category` from the file's top-level subfolder under `inbox/` (e.g., `inbox/medical/guide.pdf` -> `medical`), defaulting to `general` for files placed directly in `inbox/`.
- The system shall prepend the standard YAML frontmatter metadata header (`source_file`, `doc_id`, `ingested_at` in ISO-8601 UTC, and `category`) to every normalized Markdown file.
- The system shall implement `ingest/fts_index.py` to initialize `data/fts.db` with:
  - `documents (doc_id TEXT PRIMARY KEY, sha256 TEXT UNIQUE, source_file TEXT, category TEXT, ingested_at TEXT, normalized_path TEXT)`
  - `chunks_fts USING fts5(doc_id UNINDEXED, source_file UNINDEXED, category UNINDEXED, section_header, content, tokenize='porter unicode61')`
- The system shall chunk normalized Markdown body text (excluding the YAML frontmatter block) by splitting on `##` and `###` Markdown headers first, capturing the active `section_header`, and then capping each chunk at approximately 1,200 characters with approximately 150 characters of overlap.
- The system shall skip files whose SHA-256 hash already exists in the `documents` table without duplicating `data/sources/` files or `chunks_fts` rows.
- The system shall implement `ingest/run_ingest.py` as a CLI/cron batch runner (`python -m ingest.run_ingest`) that recursively scans `OGR_INBOX_DIR`, normalizes and indexes each supported file, logs per-file errors without aborting the batch when a single file is malformed or unreadable, and prints a concise summary (ingested, skipped, failed counts).

**Proof Artifacts:**
- CLI: Running `python -m ingest.run_ingest` against sample `.txt`, `.md`, `.html`, `.docx`, and `.pdf` fixtures creates normalized files in `data/sources/` with valid YAML frontmatter and populates `data/fts.db`; running it a second time reports all fixtures skipped via SHA-256 deduplication.
- CLI/Log: Including a deliberately malformed file alongside valid files in `inbox/` logs an error for the malformed file while successfully ingesting the valid files, demonstrating batch fault isolation.
- Test: Automated parser and FTS5 indexer tests pass, demonstrating format conversion, frontmatter metadata, category inference, header-first chunking with size/overlap bounds, and SHA-256 deduplication.

### Unit 3: Off-Grid FTS5 Keyword Search, Baseline Stats CLI, & Smoke Tests

**Purpose:** Deliver the zero-LLM off-grid keyword search command, corpus/environment diagnostics command, and offline automated verification suite.

**Functional Requirements:**
- The system shall implement `ogr/fts.py` to execute BM25-ranked queries against `chunks_fts` (`ORDER BY bm25(chunks_fts) ASC`) returning `snippet()` excerpts, `source_file`, `category`, `section_header`, `doc_id`, and relevance rank.
- The system shall safely escape user search terms for FTS5 `MATCH` queries (neutralizing hyphens, punctuation, and accidental FTS5 operators such as `-` in `R-19` or `4,000 ft MSL`) so natural technical queries never trigger SQLite syntax errors.
- The system shall support optional `limit` (default `5`) and `category` exact-match filtering in `ogr/fts.py` and expose them via `ogr search "exact terms" [--limit 5] [--category medical]`.
- The system shall render `ogr search` results to the terminal using `rich`, showing verbatim matching snippets, `source_file`, `category`, and `section_header`, with clear non-crashing messages when `data/fts.db` does not yet exist or when zero results match.
- The system shall guarantee `ogr search` executes completely offline with zero network calls and zero Ollama/LLM invocations.
- The system shall implement `ogr stats` using `rich` to display total indexed documents, total FTS5 chunk count, database disk size (`data/fts.db` and `data/` directory), configured Ollama models (`EMBED_MODEL`, `QUERY_LLM_MODEL`), and whether `OLLAMA_HOST` is currently reachable (using a short non-blocking HTTP timeout so offline runs report `unreachable (offline)` cleanly).
- The system shall provide `tests/test_smoke.py` verifying SHA-256 deduplication, FTS5 BM25 retrieval (including hyphenated technical terms and category filtering), and `ogr --help`, `ogr search`, and `ogr stats` CLI behavior completely offline.

**Proof Artifacts:**
- CLI: `ogr search "R-19" --category construction --limit 5` prints verbatim highlighted snippets with source filename and section header in `<50ms` while Ollama is unavailable, demonstrating zero-LLM exact retrieval and safe FTS5 escaping.
- CLI: `ogr stats` prints indexed document count, FTS5 chunk count, database size, configured Ollama models, and Ollama reachability status without crashing offline.
- Test: `pytest tests/test_smoke.py` passes with exit code 0 in an offline environment without cloud API keys or a running Ollama service.

## Non-Goals (Out of Scope)

1. **On-Grid LightRAG Ingestion (`ingest/rag_index.py`)**: Cloud LLM entity/relationship extraction, local Ollama `nomic-embed-text` embedding generation, and `data/lightrag_store/` population are deferred to Spec `02-spec-lightrag-ingest-and-query`.
2. **Off-Grid LightRAG Query Engine & `ogr ask` / Default Query Command (`ogr/rag.py`, `ogr/prompts.py`)**: Local Ollama synthesis, BLUF/citation prompting, `--mode`, `--with-fts`, and default root query routing (`ogr "question"`) are deferred to Spec `02-spec-lightrag-ingest-and-query`.
3. **Interactive Chat REPL & Remote Sync (`ogr chat`, `ogr sync`)**: Multi-turn `prompt-toolkit` sessions, slash commands (`/save`, `/search`, `/mode`, `/clear`, `/exit`), and `rclone` sync automation are deferred to Spec `03-spec-interactive-chat-and-sync`.
4. **GUI or Web Interface**: `ogr` is strictly CLI-only; no web server, browser UI, or desktop GUI will be built.
5. **Cloud Embedding APIs**: No cloud embedding services will be configured or used; embedding parity via local Ollama `nomic-embed-text` is preserved as a hard architectural constraint for Spec `02`.
6. **Mandatory `docling` Installation**: `docling` will only be declared as an optional extra in `pyproject.toml`, not required or invoked by default in Spec `01`.

## Design Considerations

- **CLI-only terminal UX:** Output from `ogr search` and `ogr stats` must use `rich` panels/tables for rapid scannability on standard terminal widths without relying on external UI tools.
- **Verbatim trustworthiness:** `ogr search` output must clearly display provenance (`source_file`, `category`, `section_header`) alongside each highlighted excerpt so operators can verify exact figures directly against `data/sources/`.
- **Graceful offline & empty states:** Running `ogr search` or `ogr stats` against an uninitialized or empty `data/` directory, or when Ollama is offline, must present clear actionable messages rather than stack traces.

## Repository Standards

This is a greenfield repository containing only `off-grid-rag.md`. Implementation of this spec will establish the following repository standards:

- **Python version & packaging:** Python `>=3.11`, PEP 621 `pyproject.toml` with clean separation between off-grid runtime (`ogr/`) and on-grid ingestion (`ingest/`).
- **Code quality:** Clear type annotations, modular single-responsibility functions, PEP 8 formatting, and deterministic path handling via `pathlib.Path`.
- **Testing:** `pytest` test suite under `tests/` using `tmp_path` fixtures so tests never mutate the developer's working `data/` or `inbox/` directories and never require external network services.
- **Repository hygiene:** `.gitignore` excludes `data/`, `.env`, and build artifacts; `.env.example` documents all configuration variables without secrets.

## Technical Considerations

- **SQLite FTS5 query safety & ranking (latest best practice):** SQLite FTS5 treats hyphens (`-`) as the `NOT` operator and punctuation/keywords as query syntax, which breaks technical queries like `R-19` or `12-AWG`. `ogr/fts.py` should tokenize user input and wrap tokens in double quotes (escaping internal `"` as `""`) for safe default matching, sort results by `ORDER BY bm25(chunks_fts) ASC` (since FTS5 `bm25()` returns more negative scores for stronger matches), and call `snippet(chunks_fts, 4, ...)` targeting the 0-indexed `content` column.
- **PDF & document parsing (latest best practice):** Use `pymupdf4llm.to_markdown(path)` for fast, lightweight layout- and table-preserving PDF-to-Markdown conversion; use `beautifulsoup4` (stripping `<script>`/`<style>` tags) + `markdownify` for HTML; use `python-docx` iterating paragraphs (mapping heading styles to Markdown `#` levels) and tables (rendering Markdown pipe tables) for DOCX.
- **Transactional consistency:** Write the normalized Markdown file to `data/sources/` and insert both the `documents` metadata row and all `chunks_fts` rows inside a single SQLite transaction per document, rolling back on failure so partial/orphan index states are avoided.
- **Forward compatibility for Spec 02 CLI routing:** Structure `ogr/cli.py` cleanly as a Typer app with explicit subcommands (`search`, `stats`) so Spec `02` can attach a custom `click.Group` subclass to support `ogr "question"` alongside subcommands without breaking existing CLI invocations.
- **Zero-network guarantee & lightweight reachability check:** `ogr search` must never import or contact Ollama. `ogr stats` may use Python's stdlib `urllib.request` with a short timeout (e.g., `1.5s`) against `{OLLAMA_HOST}/api/tags` to check reachability without adding extra HTTP client dependencies.
- **Configuration note:** Normalize the markdown-formatted URL artifact in `off-grid-rag.md` so `.env.example` uses plain `INGEST_LLM_BASE_URL=https://api.deepseek.com/v1`.

## Security Considerations

- **Secret isolation:** `.env` must be listed in `.gitignore` and never committed; `.env.example` must contain placeholder values only. Proof artifacts and test outputs must never include real API keys or tokens.
- **SQL injection prevention:** All SQLite queries (`documents` lookups, inserts, category filters, and FTS5 `MATCH` queries) must use parameterized placeholders (`?`), never string interpolation.
- **Path traversal & filename sanitization:** When writing normalized files to `data/sources/<doc_id>_<sanitized_name>.md`, strip directory components and replace unsafe characters so crafted filenames cannot write outside `data/sources/`.
- **Offline privacy posture:** `ogr search` performs strictly local file reads against `data/fts.db` with zero outbound network traffic.

## Success Metrics

1. **Multi-format normalization accuracy:** 100% of supported sample fixtures (`.txt`, `.md`, `.pdf`, `.html`, `.docx`) convert to valid UTF-8 Markdown with required YAML frontmatter and preserved headings/tables.
2. **Idempotent deduplication:** Re-running `python -m ingest.run_ingest` on an unchanged `inbox/` results in `0` newly inserted documents and `0` duplicate rows in `documents` or `chunks_fts`.
3. **Zero-LLM search latency:** `ogr search` returns ranked verbatim snippets in `<50ms` on a local baseline corpus with zero LLM/Ollama calls.
4. **Offline test reliability:** 100% of automated tests in `tests/test_smoke.py` pass offline with no Ollama server running and no cloud API keys configured.

## Open Questions

1. **Batch vs. watch mode for `ingest/run_ingest.py`:** This spec assumes `ingest/run_ingest.py` runs as a one-shot batch scan (cron-friendly). Confirm whether a continuous filesystem `--watch` mode is needed later or if one-shot cron execution is sufficient.
- batch
2. **Updated file versioning policy:** When a file with the same filename is edited (producing a new SHA-256 hash), this spec assumes content-addressed storage (`<doc_id>_<sanitized_name>.md`) keeps the new version as a distinct `doc_id`. Confirm whether keeping prior versions is acceptable or if a future spec should prune older records matching the same `source_file`.
- if a new version is added, delete old entries from that same older version file. 
3. **Git repository initialization:** The workspace `/home/nick/git/ogr` is not currently a git repository. Confirm whether you want implementation to run `git init` or leave git initialization to you.
- yes, create a git repo
