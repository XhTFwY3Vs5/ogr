# AGENTS.md

`ogr` (Off-Grid RAG) is a split-pipeline, CLI-only research tool (Python >=3.11): `ingest/` prepares corpora on-grid, and `ogr/` queries them 100% off-grid on a 16 GB RAM CPU-only laptop.

## Commands

- Run tests: `.venv/bin/pytest -q` (100% offline; requires no Ollama, cloud API key, or `rclone`).
- Run CLI / ingest locally: `.venv/bin/ogr ...` and `.venv/bin/python -m ingest.run_ingest [--fts-only]`.

## Architectural Invariants

- **Split-pipeline boundary:** Keep `ogr/` strictly off-grid (local Ollama + SQLite FTS5 only; ignore `INGEST_LLM_*`). Cloud OpenAI-compatible extraction belongs exclusively in `ingest/rag_index.py`, with secrets redacted via `sanitize_error_message`.
- **Embedding parity:** Both `ingest/rag_index.py` and `ogr/rag.py` must build embeddings through `ogr.embeddings.build_local_embedding_func` (local Ollama `nomic-embed-text`, 768-dim, 8192 max tokens) so vector spaces stay identical across synced machines.
- **Lazy CLI imports & fast FTS:** Keep `lightrag`, `ogr.rag`, `prompt_toolkit`, `ogr.chat`, and `ogr.sync` lazily imported inside their command handlers in `ogr/cli.py`. `ogr search` must make zero network calls, and `search_fts()` has a `<50 ms` test budget (enforced in `tests/test_smoke.py`).
- **Default CLI routing:** `DefaultAskGroup` in `ogr/cli.py` rewrites unknown first args (`ogr "question"`) to `ask`; update `_TOP_LEVEL_FLAGS` when adding root flags.
- **Side-effect-free config:** `ogr.config.load_settings()` resolves process env > `.env` > defaults without mutating `os.environ`.
- **FTS5 escaping & provenance:** Escape all FTS5 user input through `ogr.fts.build_fts5_match_query` (preserves hyphens/operators like `R-19`, `12-AWG`, `NOT`). Normalized docs carry YAML frontmatter (`source_file`, `doc_id` = first 12 hex of SHA-256, `ingested_at`, `category` from top-level `inbox/` subfolder); re-ingesting an updated `(source_file, category)` atomically replaces FTS5 rows and deletes superseded source files and LightRAG `doc_id`s.
- **Safety boundaries:** `ogr/prompts.py` enforces BLUF answers, inline citations, `"Insufficient data in local database"` refusal, and untrusted-context framing for retrieved chunks. `ogr/sync.py` is pull-only (`rclone sync <remote> <data_dir>`) with `shell=False`, and chat history lives outside `data/` (`~/.ogr_chat_history`) so sync never overwrites it. Escape dynamic text with `rich.markup.escape` before printing to Rich consoles.

## Testing Conventions

- Keep tests 100% offline: mock/monkeypatch Ollama, LightRAG, OpenAI, and `rclone`, and point `OLLAMA_HOST` to `http://127.0.0.1:1`.
- Isolate filesystem state with `tmp_path` (`OGR_DATA_DIR`, `OGR_INBOX_DIR`, `HOME`, `monkeypatch.chdir(tmp_path)`, and `load_settings(env_file=tmp_path / "missing.env")`) so tests never touch workspace `data/`, `inbox/`, or `~/.ogr_chat_history`.

## Reference Docs

- `off-grid-rag.md` — Read for original design constraints, hardware targets, and full system architecture.
- `docs/specs/` — Read the relevant spec before changing contracts in ingestion/FTS (`01-*`), LightRAG ingest/query (`02-*`), or chat REPL/sync (`03-*`).
