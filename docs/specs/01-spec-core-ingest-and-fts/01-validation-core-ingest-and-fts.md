# 01-validation-core-ingest-and-fts.md

## 1) Executive Summary

- **Overall:** **PASS** (Gates A, B, C, D, E, F all **PASS**; 0 gates tripped)
- **Implementation Ready:** **Yes** — All 20 Functional Requirements, 11 Proof Artifacts across 4 task proof documents, and 19 offline automated tests are independently verified with clean git traceability and zero security findings.
- **Key metrics:**
  - **Requirements Verified:** `100%` (`20/20` Verified, `0` Failed, `0` Unknown)
  - **Proof Artifacts Working:** `100%` (`11/11` task proof artifacts across `4/4` proof files verified)
  - **Files Changed vs Expected:** `15/15` expected `Relevant Files` implemented (`11` core + `4` test files; `0` unmapped out-of-scope core files; `8` supporting SDD/spec/proof/baseline docs linked in commits)

### Validation Gateboard & Rubric

| Gate / Rubric | Status / Score | Notes |
| --- | --- | --- |
| **GATE A (Blocker):** No CRITICAL or HIGH issues | **PASS** | 0 CRITICAL, 0 HIGH issues found |
| **GATE B:** No `Unknown` Functional Requirements | **PASS** | 20/20 Verified, 0 Unknown |
| **GATE C:** All Proof Artifacts accessible & functional | **PASS** | 4/4 proof docs present, structured, and independently verified |
| **GATE D (Tiered File Integrity):** Core & supporting linkage | **PASS** | 11/11 core files and 4/4 test files map 1:1 to `Relevant Files`; 8 supporting docs linked |
| **GATE E:** Repository standards & patterns compliance | **PASS** | PEP 8, type annotations, `pathlib.Path`, parameterized SQL, offline `pytest` + `tmp_path` |
| **GATE F (Security):** No credentials in proof artifacts | **PASS** | Secret scan across all proof docs and `.env.example` returned 0 findings |
| **R1–R6 Rubric:** Coverage, Proofs, Integrity, Git, Evidence, Compliance | **3 / OK (all 6)** | All 6 rubric dimensions scored `3 / OK` |

---

## 2) Coverage Matrix

### Functional Requirements

| Requirement ID/Name | Status | Evidence (file, commit, or artifact) |
| --- | --- | --- |
| **FR-1.1:** `pyproject.toml` targets Python `>=3.11` with `ogr` & `ingest` packages and `ogr = "ogr.cli:app"` | Verified | `pyproject.toml` (`requires-python = ">=3.11"`, `include = ["ogr*", "ingest*"]`, `ogr = "ogr.cli:app"`); commit `b63b450`; `.venv/bin/ogr --help` exits 0 |
| **FR-1.2:** Core dependencies declared and `docling` kept optional | Verified | `pyproject.toml` (`typer`, `rich`, `python-dotenv`, `pymupdf4llm`, `beautifulsoup4`, `markdownify`, `python-docx` in `dependencies`; `docling>=2.0` in `[project.optional-dependencies].docling`); commit `b63b450` |
| **FR-1.3:** `.env.example` has all 12 keys with sanitized placeholders & plain-text URL | Verified | `.env.example` contains all 12 keys, `INGEST_LLM_BASE_URL=https://api.deepseek.com/v1`, `INGEST_LLM_API_KEY=your_api_key_here`; `01-task-01-proofs.md`; commit `b63b450` |
| **FR-1.4:** `.gitignore` excludes `data/`, `.env`, Python build/cache artifacts, and venvs | Verified | `.gitignore`; `git check-ignore -v data/ .env .venv/ __pycache__/ .pytest_cache/ build/ dist/` confirms all excluded; commit `b63b450` |
| **FR-1.5:** `ogr/config.py` loads `.env`/env with defaults, precedence, typed parsing, and derived paths | Verified | `ogr/config.py` (`Settings`, `load_settings`, `fts_db_path`, `sources_dir`, `lightrag_store_dir`); `tests/test_config.py` (4/4 pass); commit `b63b450` |
| **FR-2.1:** `ingest/parser.py` converts `.txt`, `.md`, `.pdf`, `.html`/`.htm`, `.docx` preserving headings/tables | Verified | `ingest/parser.py` (`parse_to_markdown`, `_parse_pdf`, `_parse_html`, `_parse_docx`); `tests/test_parser.py::test_parse_all_five_formats`; `01-task-02-proofs.md`; commit `f4ce280` |
| **FR-2.2:** SHA-256 digest, 12-hex `doc_id`, sanitized filename, output `data/sources/<doc_id>_<sanitized>.md` | Verified | `ingest/parser.py` (`compute_sha256`, `derive_doc_id`, `sanitize_filename`, `normalize_document`); `tests/test_parser.py`; commit `f4ce280` |
| **FR-2.3:** `category` inferred from top-level subfolder under `inbox/`, defaulting to `general` | Verified | `ingest/parser.py::infer_category`; `tests/test_parser.py::test_infer_category_from_inbox_subfolders`; commit `f4ce280` |
| **FR-2.4:** Standard YAML frontmatter (`source_file`, `doc_id`, ISO-8601 UTC `ingested_at`, `category`) | Verified | `ingest/parser.py::_build_frontmatter`; `tests/test_parser.py::test_normalize_document_writes_frontmatter_and_stays_in_sources_dir`; commit `f4ce280` |
| **FR-2.5:** `ingest/fts_index.py` initializes `documents` and `chunks_fts` (`porter unicode61`) in `data/fts.db` | Verified | `ingest/fts_index.py::init_fts_db`; `tests/test_fts_index.py::test_init_fts_db_creates_schema_with_porter_unicode61`; commit `45b313c` |
| **FR-2.6:** Chunking strips YAML frontmatter, splits on `##`/`###` with `section_header`, caps ~1,200 chars / ~150 overlap | Verified | `ingest/fts_index.py` (`strip_yaml_frontmatter`, `chunk_markdown`); `tests/test_fts_index.py::test_chunk_markdown_strips_frontmatter_tracks_headers_and_bounds`; commit `45b313c` |
| **FR-2.7:** SHA-256 deduplication skips unchanged files & replaces prior versions on `(source_file, category)` update | Verified | `ingest/fts_index.py` (`is_sha256_ingested`, `index_document`); `tests/test_fts_index.py::test_deduplication_and_version_replacement_with_category_isolation`; `01-task-03-proofs.md`; commit `45b313c` |
| **FR-2.8:** `ingest/run_ingest.py` recursively scans `OGR_INBOX_DIR`, isolates per-file errors, prints summary | Verified | `ingest/run_ingest.py::run_ingest`; `tests/test_fts_index.py::test_run_ingest_batch_fault_isolation`; independent 3-run CLI check (`ingested=5`, `skipped=5`, `updated=1 failed=1`); commit `45b313c` |
| **FR-3.1:** `ogr/fts.py` executes BM25-ranked queries (`ORDER BY bm25(chunks_fts) ASC`) returning `snippet()` & provenance | Verified | `ogr/fts.py` (`SearchResult`, `search_fts`); `tests/test_smoke.py::test_end_to_end_ingest_dedup_replacement_and_fast_search`; commit `8fca89c` |
| **FR-3.2:** Safe FTS5 `MATCH` escaping neutralizes hyphens, punctuation, and operators (`R-19`, `4,000 ft MSL`) | Verified | `ogr/fts.py::build_fts5_match_query`; `tests/test_smoke.py::test_build_fts5_match_query_escapes_technical_terms_and_operators`; commit `8fca89c` |
| **FR-3.3:** Optional `limit` (default 5) and `category` exact-match filtering via `ogr search` | Verified | `ogr/fts.py::search_fts`, `ogr/cli.py::search`; `tests/test_smoke.py`; independent `ogr search "R-19" --category construction --limit 5`; commit `8fca89c` |
| **FR-3.4:** Rich terminal rendering of snippets + provenance, graceful missing-DB & zero-match handling | Verified | `ogr/cli.py::search`; `tests/test_smoke.py::test_cli_help_search_and_stats_offline`; `01-task-04-proofs.md`; commit `8fca89c` |
| **FR-3.5:** `ogr search` executes completely offline with zero network calls and zero Ollama/LLM invocations | Verified | AST import check on `ogr/fts.py` (`['__future__', 'dataclasses', 'pathlib', 'sqlite3']`); `tests/test_smoke.py::test_ogr_search_makes_zero_network_calls`; commit `8fca89c` |
| **FR-3.6:** `ogr stats` displays doc/chunk counts, disk sizes, models, and short-timeout Ollama reachability | Verified | `ogr/cli.py::stats` (`_check_ollama_reachable` with `timeout=1.5`); `tests/test_smoke.py::test_cli_help_search_and_stats_offline`; independent `ogr stats` check; commit `8fca89c` |
| **FR-3.7:** `tests/test_smoke.py` verifies deduplication, BM25 FTS5 retrieval, and CLI behavior completely offline | Verified | `tests/test_smoke.py` (4/4 pass offline in 0.80s; full suite 19/19 pass in 1.47s); commit `8fca89c` |

### Repository Standards

| Standard Area | Status | Evidence & Compliance Notes |
| --- | --- | --- |
| **Coding Standards** | Verified | PEP 8 formatting, explicit type annotations, modular single-responsibility functions, deterministic `pathlib.Path` handling across `ogr/` and `ingest/` |
| **Testing Patterns** | Verified | All 4 test modules under `tests/` use `pytest` + `tmp_path` isolation with zero network or Ollama dependencies (`19 passed in 1.47s`) |
| **Quality Gates** | Verified | `py_compile` clean; AST scan confirms 0 dynamic SQL string interpolations in `execute()` calls; AST scan confirms 0 network imports in `ogr/fts.py` |
| **Repository Hygiene** | Verified | `.gitignore` verified via `git check-ignore`; `.env.example` sanitized; `git status --short` clean before validation report |
| **Git Traceability** | Verified | 4 atomic conventional commits (`b63b450`, `f4ce280`, `45b313c`, `8fca89c`) each referencing `Related to T01..T04 in Spec 01` |

### Proof Artifacts

| Unit/Task | Proof Artifact | Status | Verification Result |
| --- | --- | --- | --- |
| **Task 1.0 (Unit 1)** | `01-proofs/01-task-01-proofs.md` (`git status`, `ogr --help`, `.env.example`, `pytest tests/test_config.py`) | Verified | Structured proof doc present; `.venv/bin/ogr --help` exits 0 listing `search` and `stats`; `test_config.py` passes (4/4) |
| **Task 2.0 (Unit 2)** | `01-proofs/01-task-02-proofs.md` (5-format normalization demo, `pytest tests/test_parser.py`) | Verified | Structured proof doc present; 5-format conversion & frontmatter verified; `test_parser.py` passes (6/6) |
| **Task 3.0 (Unit 2)** | `01-proofs/01-task-03-proofs.md` (batch ingest, deduplication, version update, fault isolation, `pytest tests/test_fts_index.py`) | Verified | Structured proof doc present; independent 3-run CLI ingest reproduces `ingested=5`, `skipped=5`, `updated=1 failed=1`; `test_fts_index.py` passes (5/5) |
| **Task 4.0 (Unit 3)** | `01-proofs/01-task-04-proofs.md` (`ogr search` `<50ms`, `ogr stats` offline, `pytest tests/test_smoke.py`) | Verified | Structured proof doc present; `ogr search` & `ogr stats` verified offline with exit 0; `test_smoke.py` passes (4/4; `<50ms` asserted) |

---

## 3) Validation Issues

No **CRITICAL**, **HIGH**, or **MEDIUM** validation issues were found.

| Severity | Issue | Impact | Recommendation |
| --- | --- | --- | --- |
| LOW | Pre-existing audit note: greenfield repository does not yet include a root `README.md` or `AGENTS.md` | Non-blocking; repository conventions are documented in `off-grid-rag.md` and Spec 01 | Optionally add a concise root `README.md` documenting install, ingest, search, and test commands when ready |

---

## 4) Evidence Appendix

### Git Commits Analyzed & File Classification

1. `b63b450` (`Related to T01 in Spec 01`) — Repo init, `.gitignore`, `pyproject.toml`, `.env.example`, `ogr/__init__.py`, `ingest/__init__.py`, `ogr/config.py`, `ogr/cli.py`, `tests/test_config.py`, `01-task-01-proofs.md`, plus baseline spec/audit/task docs and `off-grid-rag.md`.
2. `f4ce280` (`Related to T02 in Spec 01`) — `ingest/parser.py`, `tests/test_parser.py`, `01-task-02-proofs.md`, task status update.
3. `45b313c` (`Related to T03 in Spec 01`) — `ingest/fts_index.py`, `ingest/run_ingest.py`, `tests/test_fts_index.py`, `01-task-03-proofs.md`, task status update.
4. `8fca89c` (`Related to T04 in Spec 01`) — `ogr/fts.py`, `ogr/cli.py` completion, `tests/test_smoke.py`, `01-task-04-proofs.md`, task status update.

- **Core implementation files (11/11 mapped to `Relevant Files`):** `.gitignore`, `pyproject.toml`, `.env.example`, `ogr/__init__.py`, `ogr/config.py`, `ogr/fts.py`, `ogr/cli.py`, `ingest/__init__.py`, `ingest/parser.py`, `ingest/fts_index.py`, `ingest/run_ingest.py`.
- **Supporting verification/spec files (12, all linked):** `tests/test_config.py`, `tests/test_parser.py`, `tests/test_fts_index.py`, `tests/test_smoke.py`, `docs/specs/01-spec-core-ingest-and-fts/01-spec-core-ingest-and-fts.md`, `01-tasks-core-ingest-and-fts.md`, `01-audit-core-ingest-and-fts.md`, `01-proofs/01-task-01-proofs.md`..`04-proofs.md`, and `off-grid-rag.md`.

### Independent Verification Commands & Results

- `.venv/bin/pytest -v`: **19 passed in 1.47s** (`test_config.py`, `test_fts_index.py`, `test_parser.py`, `test_smoke.py`).
- `.venv/bin/ogr --help`: exited `0`, listed `search` and `stats`.
- `pyproject.toml` inspection (`tomllib`): confirmed `dependencies`, optional `docling` and `dev` extras, and `ogr = "ogr.cli:app"`.
- AST inspection of `ogr/fts.py`: imports limited strictly to `['__future__', 'dataclasses', 'pathlib', 'sqlite3']`.
- AST SQL safety scan (`ingest/fts_index.py`, `ogr/fts.py`, `ogr/cli.py`): `unsafe_lines=[]` (0 dynamic string interpolations in `execute()`).
- Secret pattern scan across `01-proofs/*.md` and `.env.example`: `[]` (0 findings).
- Proof structure check across `01-task-01-proofs.md`..`01-task-04-proofs.md`: all 4 contain descriptive titles, `Task Summary`, `What This Task Proves`, `Evidence Summary`, per-artifact context, and `Reviewer Conclusion`.
- Independent `/tmp` offline end-to-end CLI check (`OLLAMA_HOST=http://127.0.0.1:1`, no `INGEST_LLM_API_KEY`):
  - `python -m ingest.run_ingest` Run 1: `Ingest summary: ingested=5 updated=0 skipped=0 failed=0`
  - `python -m ingest.run_ingest` Run 2: `Ingest summary: ingested=0 updated=0 skipped=5 failed=0`
  - `python -m ingest.run_ingest` Run 3 (with updated file + corrupt PDF): `Ingest summary: ingested=0 updated=1 skipped=4 failed=1` (`bad.pdf` error logged on stderr)
  - `ogr search "R-19" --category construction --limit 5`: exit `0`, returned `framing.md` match with `[R-19]` snippet
  - `ogr stats`: exit `0`, displayed `nomic-embed-text`, `qwen3:8b`, and `unreachable (offline)`

**Validation Completed:** 2026-12-17T06:50:00-06:00
**Validation Performed By:** Gemini
