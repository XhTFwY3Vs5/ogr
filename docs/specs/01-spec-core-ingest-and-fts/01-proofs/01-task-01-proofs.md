# Task 01 Proofs - Repository, Package Scaffold, Configuration, and CLI Entry Point

## Task Summary

This task initialized the `ogr` git repository, established the `.gitignore` and PEP 621 `pyproject.toml` package layout (`ogr` and `ingest` with `docling` isolated as an optional extra), added `.env.example` with sanitized placeholders, implemented typed `.env`/environment configuration loading in `ogr/config.py`, and wired the `ogr` CLI entry point (`search` and `stats` stubs) in `ogr/cli.py`.

## What This Task Proves

- The workspace is an initialized git repository whose `.gitignore` excludes `.venv/`, `data/`, `.env`, and Python build/cache artifacts.
- `pyproject.toml` installs cleanly in editable mode (`pip install -e ".[dev]"`) and registers the `ogr` CLI entry point listing `search` and `stats`.
- `.env.example` defines all 12 documented configuration keys with sanitized placeholder values and a plain-text `INGEST_LLM_BASE_URL`.
- `ogr/config.py` loads `.env` values, enforces process environment override precedence, parses numeric types (`OLLAMA_NUM_CTX`, `OLLAMA_TEMP`), and resolves derived `pathlib.Path` properties (`fts_db_path`, `sources_dir`, `lightrag_store_dir`).

## Evidence Summary

- `git status --short` lists only tracked/source files and omits `.venv/`, `.pytest_cache/`, and `ogr.egg-info/`.
- `.venv/bin/ogr --help` exits with code 0 and lists `search` and `stats`.
- `.env.example` contains all 12 configuration keys with `INGEST_LLM_BASE_URL=https://api.deepseek.com/v1` and placeholder `INGEST_LLM_API_KEY=your_api_key_here`.
- `.venv/bin/pytest tests/test_config.py -v` passes all 4 configuration unit tests.

## Artifact: Git repository and `.gitignore` hygiene

**What it proves:** The repository is initialized and excludes virtual environments, caches, `.env`, and `data/` from version control.

**Why it matters:** Prevents committing local corpora, build artifacts, or API keys.

**Command:**

```bash
git status --short
```

**Result summary:** `git status --short` shows only project files and excludes `.venv/`, `.pytest_cache/`, and `ogr.egg-info/`.

```text
?? .env.example
?? .gitignore
?? docs/
?? ingest/
?? off-grid-rag.md
?? ogr/
?? pyproject.toml
?? tests/
```

## Artifact: Editable install and `ogr --help` CLI entry point

**What it proves:** `pyproject.toml` correctly packages `ogr` and `ingest` and exposes the `ogr` console script with `search` and `stats` commands.

**Why it matters:** Confirms the CLI entry point works out of the box and is ready for Spec 01 and future Spec 02 extensions.

**Command:**

```bash
.venv/bin/ogr --help
```

**Result summary:** Exits with code 0 and displays `search` and `stats` subcommands.

```text
 Usage: ogr [OPTIONS] COMMAND [ARGS]...

 Off-Grid RAG CLI: zero-LLM keyword search and local diagnostics.

╭─ Options ────────────────────────────────────────────────────────────────────╮
│ --install-completion        <bool>  Install completion for the current       │
│                                     shell.                                   │
│ --show-completion           <bool>  Show completion for the current shell,   │
│                                     to copy it or customize the              │
│                                     installation.                            │
│ --help                      <bool>  Show this message and exit.              │
╰──────────────────────────────────────────────────────────────────────────────╯
╭─ Commands ───────────────────────────────────────────────────────────────────╮
│ search  Run an off-grid, zero-LLM SQLite FTS5 keyword search.                │
│ stats   Display corpus statistics, configured models, and Ollama             │
│         reachability.                                                        │
╰──────────────────────────────────────────────────────────────────────────────╯
```

## Artifact: Sanitized `.env.example` configuration template

**What it proves:** All 12 configuration variables are documented with sanitized placeholder values and plain-text `INGEST_LLM_BASE_URL`.

**Why it matters:** Establishes a safe onboarding template without secrets or markdown-corrupted URLs.

**Artifact path:** `.env.example`

**Result summary:** Contains all 12 keys with `INGEST_LLM_BASE_URL=https://api.deepseek.com/v1` and `INGEST_LLM_API_KEY=your_api_key_here`.

```ini
# Shared paths
OGR_DATA_DIR=./data
OGR_INBOX_DIR=./inbox

# Ollama (Used for embeddings on-grid + LLM/embeddings off-grid)
OLLAMA_HOST=http://localhost:11434
EMBED_MODEL=nomic-embed-text
QUERY_LLM_MODEL=qwen3:8b
OLLAMA_NUM_CTX=16384
OLLAMA_TEMP=0.1
OLLAMA_KEEP_ALIVE=5m

# On-grid Ingestion LLM (OpenAI-compatible)
INGEST_LLM_BASE_URL=https://api.deepseek.com/v1
INGEST_LLM_API_KEY=your_api_key_here
INGEST_LLM_MODEL=deepseek-chat

# Off-grid Sync
RCLONE_REMOTE=remote:ogr-data
```

## Artifact: Configuration unit test suite

**What it proves:** `ogr/config.py` resolves defaults, `.env` overrides, process environment precedence, numeric parsing, error handling, and derived paths.

**Why it matters:** Both `ingest` and `ogr` depend on deterministic configuration loading across on-grid and off-grid environments.

**Command:**

```bash
.venv/bin/pytest tests/test_config.py -v
```

**Result summary:** All 4 tests passed in 0.70s.

```text
============================= test session starts ==============================
platform linux -- Python 3.12.3, pytest-9.2.0, pluggy-1.7.0 -- /home/nick/git/ogr/.venv/bin/python3
cachedir: .pytest_cache
rootdir: /home/nick/git/ogr
configfile: pyproject.toml
collecting ... 
collected 4 items                                                              

tests/test_config.py::test_load_settings_defaults PASSED                 [ 25%]
tests/test_config.py::test_derived_paths PASSED                          [ 50%]
tests/test_config.py::test_env_file_and_process_env_precedence PASSED    [ 75%]
tests/test_config.py::test_invalid_numeric_values_raise PASSED           [100%]

============================== 4 passed in 0.70s ===============================
```

## Reviewer Conclusion

Task 01 establishes a clean, reproducible Python 3.12 package scaffold, sanitized `.env.example`, tested configuration loader, and working `ogr` CLI entry point ready for Task 02 document parsing.
