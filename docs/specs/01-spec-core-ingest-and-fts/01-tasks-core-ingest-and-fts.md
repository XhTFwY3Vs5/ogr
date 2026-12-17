## Relevant Files

| File | Why It Is Relevant |
| --- | --- |
| `.gitignore` | Excludes `data/`, `.env`, Python build/cache artifacts, and virtual environments from git. |
| `pyproject.toml` | PEP 621 package metadata targeting Python `>=3.11`, packages `ogr` and `ingest`, core dependencies, optional `docling` extra, `dev` test extra, and `ogr = "ogr.cli:app"` CLI entry point. |
| `.env.example` | Documents all 12 configuration variables with sanitized placeholder values and plain-text `INGEST_LLM_BASE_URL`. |
| `ogr/__init__.py` | Marks `ogr` as an importable Python package. |
| `ogr/config.py` | Loads `.env` and environment variables with documented defaults, type parsing, and derived `pathlib.Path` properties (`fts_db_path`, `sources_dir`, `lightrag_store_dir`). |
| `ogr/fts.py` | Off-grid, zero-network SQLite FTS5 query helper with safe `MATCH` escaping, BM25 ranking, `snippet()` excerpts, and optional `category`/`limit` filtering. |
| `ogr/cli.py` | Typer + Rich CLI defining `ogr search` and `ogr stats`, structured for forward-compatible Spec 02 default-query routing. |
| `ingest/__init__.py` | Marks `ingest` as an importable Python package. |
| `ingest/parser.py` | Multi-format document converter (`.txt`, `.md`, `.pdf`, `.html`/`.htm`, `.docx`) to UTF-8 Markdown with SHA-256 `doc_id`, category inference, sanitized output filenames, and YAML frontmatter. |
| `ingest/fts_index.py` | SQLite FTS5 initializer (`documents` + `chunks_fts`), YAML-stripping `##`/`###` header-aware chunker, transactional indexing, SHA-256 deduplication, and old-version cleanup. |
| `ingest/run_ingest.py` | One-shot CLI/cron batch runner (`python -m ingest.run_ingest`) scanning `OGR_INBOX_DIR`, orchestrating normalization and FTS5 indexing with per-file fault isolation and summary reporting. |
| `tests/test_config.py` | Unit tests for `.env`/environment override precedence, numeric type parsing, defaults, and derived paths in `ogr/config.py`. |
| `tests/test_parser.py` | Unit tests for `.txt`/`.md`/`.pdf`/`.html`/`.docx` parsing, SHA-256 `doc_id`, category inference, YAML frontmatter, and path-traversal-safe filename sanitization. |
| `tests/test_fts_index.py` | Unit tests for FTS5 schema creation, parameterized SQL, header-aware chunking with size/overlap bounds, transactional rollback, SHA-256 deduplication, old-version replacement, and batch fault isolation. |
| `tests/test_smoke.py` | End-to-end offline smoke tests verifying deduplication, old-version replacement, BM25 FTS5 retrieval (hyphenated terms, category filters, `<50ms` latency), zero-network search, and `ogr --help`, `ogr search`, and `ogr stats` CLI behavior. |

### Notes

- Place automated tests under `tests/` using `pytest` and `tmp_path` fixtures so tests never mutate working `data/` or `inbox/` directories and never require network access, cloud API keys, or a running Ollama service.
- Run targeted test modules with `pytest tests/test_<name>.py` and the full suite with `pytest`.
- Follow PEP 8 formatting, explicit type annotations, modular single-responsibility functions, deterministic `pathlib.Path` handling, and parameterized SQL (`?`) for every SQLite query.
- **Version replacement rule (Open Question #2):** Match prior versions on `(source_file, category)` with a different `sha256`. When a newer version of the same file is ingested, delete the prior `documents` row and its `chunks_fts` rows inside the same SQLite transaction and remove the superseded normalized Markdown file in `data/sources/` so same-named files in different categories remain isolated.

## Tasks

### [x] 1.0 Initialize Repository, Package Scaffold, Shared Configuration, and CLI Entry Point

#### 1.0 Proof Artifact(s)

- Git/Diff: `git status` in the initialized repository shows `.gitignore` excludes `data/`, `.env`, virtual environments, and Python build/cache artifacts (Unit 1 scaffold, Open Question #3, Security secret isolation).
- CLI: `ogr --help` exits with code 0 and lists `search` and `stats` subcommands after editable install (`pip install -e ".[dev]"`), demonstrating `pyproject.toml` package layout (`ogr`, `ingest`), optional `docling` extra isolation, and CLI entry point wiring (Unit 1 FRs).
- File: `.env.example` contains all 12 documented configuration keys with sanitized placeholder values and plain-text `INGEST_LLM_BASE_URL=https://api.deepseek.com/v1` (Unit 1 FRs, Technical/Security considerations).
- Test: `pytest tests/test_config.py` passes with exit code 0, verifying `.env` and environment override precedence, typed parsing (`OLLAMA_NUM_CTX`, `OLLAMA_TEMP`), documented defaults, and derived `pathlib.Path` locations (`data/fts.db`, `data/sources/`, `data/lightrag_store/`) (Unit 1 FRs).

#### 1.0 Tasks

- [x] 1.1 Initialize the git repository at the workspace root (`git init`) and create `.gitignore` excluding `data/`, `.env`, `.venv/`, `venv/`, `__pycache__/`, `*.pyc`, `.pytest_cache/`, `*.egg-info/`, `build/`, and `dist/`.
- [x] 1.2 Create `pyproject.toml` (PEP 621, `setuptools` backend) targeting Python `>=3.11`, declaring packages `ogr` and `ingest`, registering `ogr = "ogr.cli:app"`, listing core dependencies (`typer`, `rich`, `python-dotenv`, `pymupdf4llm`, `beautifulsoup4`, `markdownify`, `python-docx`), keeping `docling` in an optional `docling` extra, and adding `pytest` under a `dev` extra.
- [x] 1.3 Create `.env.example` with all 12 documented keys (`OGR_DATA_DIR`, `OGR_INBOX_DIR`, `OLLAMA_HOST`, `EMBED_MODEL`, `QUERY_LLM_MODEL`, `OLLAMA_NUM_CTX`, `OLLAMA_TEMP`, `OLLAMA_KEEP_ALIVE`, `INGEST_LLM_BASE_URL=https://api.deepseek.com/v1`, `INGEST_LLM_API_KEY=your_api_key_here`, `INGEST_LLM_MODEL`, `RCLONE_REMOTE`) using sanitized placeholder values only.
- [x] 1.4 Create `ogr/__init__.py`, `ingest/__init__.py`, and implement `ogr/config.py` with a typed `Settings` dataclass and `load_settings(env_file: Path | None = None) -> Settings` that loads `.env` via `python-dotenv` (with process environment variables overriding `.env`), parses typed fields (`ollama_num_ctx: int`, `ollama_temp: float`, `data_dir: Path`, `inbox_dir: Path`), applies all documented defaults, and exposes derived properties `fts_db_path`, `sources_dir`, and `lightrag_store_dir`.
- [x] 1.5 Create the initial `ogr/cli.py` Typer app (`app = typer.Typer(...)`) with `search` and `stats` command stubs structured cleanly for Spec 02 `click.Group` extension, install editable (`pip install -e ".[dev]"`), verify `ogr --help` exits 0 listing `search` and `stats`, and create `tests/test_config.py` covering defaults, `.env` loading, env override precedence, type parsing, and derived paths.

### [x] 2.0 Implement Multi-Format Document Parser and Provenance-Tagged Markdown Normalization

#### 2.0 Proof Artifact(s)

- CLI/File: Normalizing sample `.txt`, `.md`, `.pdf`, `.html`/`.htm`, and `.docx` fixtures writes UTF-8 Markdown files to `data/sources/<doc_id>_<sanitized_name>.md` with valid YAML frontmatter (`source_file`, 12-hex-char `doc_id`, ISO-8601 UTC `ingested_at`, inferred `category`) and preserved headings/tables (Unit 2 parser & normalization FRs).
- Test: `pytest tests/test_parser.py` passes with exit code 0, verifying all 5 format conversions (including HTML `<script>`/`<style>` stripping and DOCX headings/pipe tables), deterministic SHA-256 `doc_id`, subfolder-to-`category` inference (with `general` fallback), and path-traversal-safe filename sanitization (Unit 2 FRs, Security path sanitization).

#### 2.0 Tasks

- [x] 2.1 Implement `compute_sha256(file_path: Path) -> str` (chunked binary read), deterministic 12-hex-character `doc_id` derivation (`sha256[:12]`), and path-traversal-safe `sanitize_filename(filename: str) -> str` (stripping directory components, replacing characters outside `[A-Za-z0-9._-]`, collapsing separators, and enforcing a non-empty stem) in `ingest/parser.py`.
- [x] 2.2 Implement `infer_category(file_path: Path, inbox_dir: Path) -> str` in `ingest/parser.py` returning the file's top-level subfolder name under `inbox_dir` (e.g., `inbox/medical/guide.pdf` -> `medical`) and defaulting to `"general"` for files located directly in `inbox_dir`.
- [x] 2.3 Implement format converters in `ingest/parser.py` for `.txt`, `.md`, `.pdf` (`pymupdf4llm.to_markdown`), `.html`/`.htm` (`beautifulsoup4` stripping `<script>`/`<style>` tags then `markdownify`), and `.docx` (`python-docx` mapping heading styles to Markdown `#` headings and rendering tables as Markdown pipe tables), plus a `parse_to_markdown(file_path: Path) -> str` dispatcher rejecting unsupported extensions with a clear `ValueError`.
- [x] 2.4 Implement `normalize_document(file_path: Path, inbox_dir: Path, sources_dir: Path) -> NormalizedDocument` in `ingest/parser.py` that prepends standard YAML frontmatter (`source_file`, `doc_id`, ISO-8601 UTC `ingested_at`, `category`), writes UTF-8 Markdown to `sources_dir / f"{doc_id}_{sanitized_stem}.md"` (verifying the resolved destination stays inside `sources_dir`), and returns structured document metadata and body text.
- [x] 2.5 Create `tests/test_parser.py` using `tmp_path` to generate sample `.txt`, `.md`, `.html` (with `<script>`/`<style>` and tables), `.docx` (with headings and a table via `python-docx`), and `.pdf` (via `pymupdf`) fixtures and verify format conversion, preserved headings/tables, YAML frontmatter, deterministic SHA-256 `doc_id`, category inference (`medical` vs. `general`), and path-traversal filename sanitization.

### [ ] 3.0 Build SQLite FTS5 Indexer, Header-Aware Chunking, Version Replacement, and Batch Ingest Runner

#### 3.0 Proof Artifact(s)

- CLI: Running `python -m ingest.run_ingest` against multi-format fixtures populates `data/fts.db` (`documents` and `chunks_fts` with `porter unicode61`) and prints ingested/skipped/failed counts; re-running on unchanged files reports all fixtures skipped with 0 duplicate rows (Unit 2 FTS5 & batch runner FRs, Open Question #1).
- CLI/Log: Re-running `python -m ingest.run_ingest` after modifying a fixture's content replaces the prior `documents` row, its `chunks_fts` rows, and its old normalized file in `data/sources/`; including a deliberately malformed file alongside valid files logs a per-file error while ingesting valid files without aborting the batch (Unit 2 fault isolation FR, Open Question #2).
- Test: `pytest tests/test_fts_index.py` passes with exit code 0, verifying schema creation, parameterized SQL queries, YAML frontmatter stripping during `##`/`###` header-first chunking (~1,200-char cap, ~150-char overlap), per-document transactional rollback on failure, SHA-256 deduplication, old-version deletion on file update, and batch fault isolation (Unit 2 FRs, Security SQL injection prevention).

#### 3.0 Tasks

- [ ] 3.1 Implement `init_fts_db(db_path: Path) -> sqlite3.Connection` in `ingest/fts_index.py` to create parent directories as needed and initialize `documents (doc_id TEXT PRIMARY KEY, sha256 TEXT UNIQUE, source_file TEXT, category TEXT, ingested_at TEXT, normalized_path TEXT)` and `chunks_fts USING fts5(doc_id UNINDEXED, source_file UNINDEXED, category UNINDEXED, section_header, content, tokenize='porter unicode61')` with all queries parameterized (`?`).
- [ ] 3.2 Implement YAML frontmatter stripping and `chunk_markdown(markdown_text: str, max_chars: int = 1200, overlap_chars: int = 150) -> list[Chunk]` in `ingest/fts_index.py` that excludes the leading `--- ... ---` block, splits first on `##` and `###` Markdown headers while tracking each chunk's active `section_header`, and caps oversized sections at ~1,200 characters with ~150 characters of overlap.
- [ ] 3.3 Implement SHA-256 deduplication lookup (`is_sha256_ingested`), old-version cleanup (matching prior `documents` rows on `(source_file, category)` with a different `sha256`, deleting their `chunks_fts` and `documents` rows inside the transaction, and unlinking their superseded `normalized_path` files in `data/sources/` after commit), and atomic single-document indexing (`index_document`) in `ingest/fts_index.py` with full rollback on error.
- [ ] 3.4 Implement `ingest/run_ingest.py` (`python -m ingest.run_ingest`) as a one-shot batch runner (Open Question #1) that loads `Settings`, initializes `data/fts.db` and `data/sources/`, recursively scans `OGR_INBOX_DIR` for supported extensions, skips files whose SHA-256 already exists before rewriting output, normalizes and indexes new/updated files (replacing older versions per Open Question #2), isolates and logs per-file malformed/unreadable errors without aborting the batch (removing newly written normalized files if DB indexing fails), and prints a concise summary (ingested, updated, skipped, failed counts).
- [ ] 3.5 Create `tests/test_fts_index.py` using `tmp_path` to verify `documents`/`chunks_fts` schema (`porter unicode61`), YAML frontmatter exclusion and `##`/`###` header-aware chunking size/overlap bounds, SHA-256 idempotent deduplication, old-version deletion when a file is updated (without affecting same-named files in another category), transactional rollback on simulated DB failure, and `run_ingest` batch fault isolation with a deliberately malformed file alongside valid files.

### [ ] 4.0 Implement Off-Grid FTS5 Search (`ogr search`), Baseline Diagnostics (`ogr stats`), and Offline Smoke Test Suite

#### 4.0 Proof Artifact(s)

- CLI: `ogr search "R-19" --category construction --limit 5` renders Rich-formatted verbatim snippets with `source_file`, `category`, and `section_header` in `<50ms` completely offline without Ollama or syntax errors on hyphenated/punctuated queries; missing/empty database states exit cleanly with clear messages (Unit 3 search FRs).
- CLI: `ogr stats` renders Rich diagnostics showing total indexed documents, total FTS5 chunk count, `data/fts.db` and `data/` disk sizes, configured `EMBED_MODEL` and `QUERY_LLM_MODEL`, and `unreachable (offline)` reachability status within the short HTTP timeout when Ollama is unavailable (Unit 3 stats FRs).
- Test: `pytest tests/test_smoke.py` passes with exit code 0 in an offline environment without cloud API keys or a running Ollama daemon, verifying SHA-256 deduplication, old-version replacement, BM25 FTS5 retrieval (hyphenated terms, category filtering, limit), zero-network search execution, and `ogr --help`, `ogr search`, and `ogr stats` CLI behavior (Unit 3 smoke test FRs).

#### 4.0 Tasks

- [ ] 4.1 Implement `build_fts5_match_query(raw_query: str) -> str` in `ogr/fts.py` to tokenize user search text, escape embedded double quotes (`"` -> `""`), and quote each token so technical strings and FTS5 operators (`R-19`, `12-AWG`, `4,000 ft MSL`, `NOT`, `OR`, `*`) never cause SQLite FTS5 syntax errors, returning `""` for blank queries.
- [ ] 4.2 Implement `search_fts(db_path: Path, query: str, limit: int = 5, category: str | None = None) -> list[SearchResult]` in `ogr/fts.py` using strictly local parameterized SQLite queries (`?`), optional exact `category` filtering, `ORDER BY bm25(chunks_fts) ASC`, and `snippet(chunks_fts, 4, '[', ']', '...', 24)` excerpts returning `doc_id`, `source_file`, `category`, `section_header`, `snippet`, and `rank`, with zero network or Ollama imports/calls.
- [ ] 4.3 Complete `ogr search` in `ogr/cli.py` (`ogr search QUERY [--limit 5] [--category CATEGORY]`) using `rich` panels/tables to display verbatim matching snippets with `source_file`, `category`, and `section_header`, and handle missing `data/fts.db`, blank queries, and zero matches gracefully with clear messages and exit code 0.
- [ ] 4.4 Complete `ogr stats` in `ogr/cli.py` using `rich` to display indexed document count, FTS5 chunk count, `data/fts.db` and `data/` disk sizes, configured `EMBED_MODEL` and `QUERY_LLM_MODEL`, and Ollama reachability checked via stdlib `urllib.request.urlopen(f"{ollama_host.rstrip('/')}/api/tags", timeout=1.5)` reporting `reachable` or `unreachable (offline)` cleanly even when offline or when `data/` is uninitialized.
- [ ] 4.5 Create `tests/test_smoke.py` running completely offline (no cloud API keys, unreachable/mocked `OLLAMA_HOST`, `tmp_path` isolation) to verify end-to-end ingestion, SHA-256 deduplication, old-version replacement, BM25 FTS5 search including hyphenated technical terms (`R-19`), `--category` and `--limit` filtering, `<50ms` search execution time on baseline fixtures, zero-network behavior in `ogr search`, and `typer.testing.CliRunner` checks for `ogr --help`, `ogr search` (hit, zero-hit, missing DB), and `ogr stats` (populated DB, missing DB, offline Ollama).
