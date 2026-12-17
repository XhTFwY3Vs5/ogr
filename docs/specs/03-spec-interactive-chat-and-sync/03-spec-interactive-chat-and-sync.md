# 03-spec-interactive-chat-and-sync.md

## Introduction/Overview

`ogr` (Off-Grid RAG) already delivers multi-format ingestion with SHA-256 deduplication and instant SQLite FTS5 keyword search (Spec `01-spec-core-ingest-and-fts`) plus split-pipeline LightRAG ingestion and stateless off-grid querying via `ogr "question"` / `ogr ask` (Spec `02-spec-lightrag-ingest-and-query`). This third specification (`03-spec-interactive-chat-and-sync`) completes the CLI workflow defined in `off-grid-rag.md` by adding a persistent multi-turn off-grid research REPL (`ogr chat`) and safe on-grid corpus synchronization (`ogr sync`).

Delivering this slice lets field operators conduct iterative, multi-turn off-grid investigations with persistent command history, mid-chat zero-LLM FTS5 lookups, runtime query-mode switching, and Markdown transcript export, while giving them a single previewable command to pull newly ingested `data/` stores from an `rclone` remote whenever connectivity is available.

## Goals

- Add `prompt-toolkit` to `pyproject.toml` and extend `ogr/rag.py` (`aquery_rag` and `query_rag`) to forward bounded multi-turn `conversation_history` into LightRAG `QueryParam` while preserving 100% off-grid Ollama execution and stateless `ogr ask` compatibility.
- Implement `ogr chat` as a persistent interactive REPL using `prompt-toolkit` (`PromptSession` + persistent `FileHistory` stored outside `data/`), Rich Markdown rendering, and graceful `Ctrl+C` / `Ctrl+D` terminal handling.
- Support all five in-session slash commands (`/save <path.md>`, `/search <terms>`, `/mode <local|global|hybrid|naive>`, `/clear`, `/exit`), keeping `/search` 100% zero-LLM and exporting clean Markdown transcripts on `/save`.
- Implement `ogr sync` to pull updated corpus databases safely via `rclone sync <RCLONE_REMOTE> <OGR_DATA_DIR>` using argument-list subprocess execution (never `shell=True`), with `--dry-run` preview, preflight validation, and clean exit-code handling.
- Verify multi-turn RAG history forwarding, REPL session and slash-command behavior, `rclone sync` invocation and error paths, and the full CLI command surface (`ask`, `chat`, `search`, `sync`, `stats`) through an offline `pytest` suite requiring no live Ollama daemon, cloud API keys, or configured `rclone` remote.

## User Stories

- **As a field operator running off-grid**, I want to start a persistent interactive session via `ogr chat` with multi-turn memory, arrow-key input history, mid-chat `/search` keyword lookups, `/mode` switching, `/clear` resets, and `/save` Markdown transcript exports so that I can work through multi-step technical problems without losing context or waiting on an LLM for exact number lookups.
- **As an off-grid researcher temporarily connected on-grid**, I want to run `ogr sync --dry-run` to preview changes and `ogr sync` to pull updated `data/` databases from my configured `rclone` remote so that my off-grid laptop stays synchronized with newly ingested documents without manually crafting destructive sync commands.
- **As a system maintainer**, I want `ogr chat` and `ogr sync` to keep `ogr search` fast (`<50ms`, zero-LLM), handle missing binaries or offline Ollama services cleanly without Python tracebacks, and remain fully verifiable via deterministic offline tests.

## Demoable Units of Work

### Unit 1: Dependency Setup & Multi-Turn RAG Conversation History

**Purpose:** Add `prompt-toolkit` to project dependencies and extend `ogr/rag.py` so multi-turn chat sessions can pass bounded conversation history into LightRAG while preserving identical stateless behavior for `ogr ask`.

**Functional Requirements:**
- The system shall add `prompt-toolkit>=3.0` to `pyproject.toml` dependencies while preserving Python `>=3.11` compatibility and keeping `docling` optional.
- The system shall extend `aquery_rag(...)` and `query_rag(...)` in `ogr/rag.py` with an optional keyword parameter `conversation_history: Sequence[dict[str, str]] | None = None` (defaulting to `None`).
- The system shall normalize provided `conversation_history` entries into `{"role": "user" | "assistant", "content": str}` dictionaries and bound the history passed into `lightrag.QueryParam(conversation_history=...)` to the most recent 6 turn pairs (12 messages) by default so multi-turn sessions stay safely within the `OLLAMA_NUM_CTX=16384` context budget on 16GB RAM laptops.
- The system shall preserve identical behavior for stateless callers (`conversation_history=None` or empty), continue forwarding mandatory Ollama options (`num_ctx`, `temperature`, `keep_alive`) and local `nomic-embed-text` embeddings, and never invoke any cloud API.

**Proof Artifacts:**
- CLI: Running `.venv/bin/python -c "import prompt_toolkit"` exits with code 0, demonstrating dependency installation.
- Test: Automated tests for `ogr/rag.py` pass offline with mocked LightRAG/Ollama clients, demonstrating `conversation_history` forwarding to `QueryParam`, bounded window truncation when history exceeds the turn cap, and unchanged stateless `query_rag` / `ogr ask` execution.

### Unit 2: Interactive Multi-Turn Chat REPL (`ogr chat`) & Slash Commands

**Purpose:** Deliver the persistent off-grid research REPL (`ogr chat`) with `prompt-toolkit` history, Rich Markdown output, and all five slash commands.

**Functional Requirements:**
- The system shall implement the interactive chat session in a dedicated module (`ogr/chat.py`) and expose `ogr chat [--mode hybrid|local|global|naive] [--with-fts]` in `ogr/cli.py`, importing `ogr.chat` lazily inside the `chat` command handler so `ogr search` never imports `prompt_toolkit` or `lightrag` and retains `<50ms` performance.
- The system shall validate `--mode` at startup via `validate_query_mode` (default `hybrid`) and print a concise startup banner showing the active query mode, whether `--with-fts` is enabled, the configured `QUERY_LLM_MODEL`, and available slash commands (`/save`, `/search`, `/mode`, `/clear`, `/exit`).
- The system shall instantiate a single `prompt_toolkit.PromptSession` per REPL run backed by persistent `FileHistory` stored outside `data/` (defaulting to `~/.ogr_chat_history` with tilde expansion via `Path.expanduser()`), falling back gracefully to in-memory history if the history file cannot be created or written, so `rclone sync` never deletes REPL input history.
- The system shall handle terminal interrupts cleanly:
  - `KeyboardInterrupt` (`Ctrl+C`) cancels the current prompt line and continues the REPL loop.
  - `EOFError` (`Ctrl+D`) exits the REPL cleanly with exit code 0.
  - Blank or whitespace-only inputs are ignored without invoking Ollama or mutating history.
- The system shall route non-slash user prompts to `query_rag(question, mode=active_mode, with_fts=with_fts, conversation_history=history, settings=settings)`, render the response with `rich.markdown.Markdown`, and append the user and assistant messages to both the in-memory `conversation_history` and session transcript.
- The system shall catch query/runtime failures (`RagStoreNotInitializedError`, `OllamaConnectionError`, `RagError`, or unexpected query exceptions) inside the REPL loop, print a concise actionable error message, and keep the session alive without recording a partial or failed turn.
- The system shall support the following in-session slash commands:
  - `/save <path.md>`: Write the full current session transcript (with a Markdown metadata header recording export timestamp, active mode, and model, followed by all recorded turns in chronological order) to `<path.md>` (expanding `~` and creating missing parent directories), printing the saved path; if `<path.md>` is omitted or cannot be written, print a clear error/usage hint without crashing the session.
  - `/search <terms>`: Run an instant, zero-LLM SQLite FTS5 keyword search via `ogr.fts.search_fts` (default limit 5) and display verbatim snippets with `source_file`, `category`, and `section_header` in Rich panels without invoking Ollama or altering LightRAG `conversation_history`; handle missing `<terms>`, missing `data/fts.db`, or zero matches cleanly.
  - `/mode <local|global|hybrid|naive>`: Validate the requested mode via `validate_query_mode` and update the active mode for subsequent turns, printing confirmation; when invoked with no argument, print the active mode; when invoked with an invalid mode, display valid modes without changing the active mode.
  - `/clear`: Clear the in-memory `conversation_history` and session transcript and print a confirmation message.
  - `/exit`: Print a short farewell and exit the REPL cleanly with exit code 0.
- The system shall recognize unknown `/...` slash commands and print a clear error listing supported commands instead of sending the typo to the LLM.

**Proof Artifacts:**
- CLI: `ogr chat --help` exits with code 0 and documents `--mode`, `--with-fts`, and interactive slash commands.
- Test: Automated tests in `tests/test_chat.py` pass offline using `prompt_toolkit.input.create_pipe_input()` + `DummyOutput()` (or injectable session) and mocked `query_rag`, demonstrating multi-turn history passing across turns, `/mode` switching and validation, `/search` zero-LLM FTS5 lookup, `/save <path.md>` Markdown export, `/clear` reset, `/exit` and `EOFError` clean exit, `KeyboardInterrupt` recovery, unknown slash-command handling, and non-crashing error recovery when Ollama is unreachable.

### Unit 3: Remote Database Sync (`ogr sync`), CLI Integration, & Offline Smoke Suite

**Purpose:** Deliver safe `rclone`-backed remote database pull synchronization (`ogr sync`) and verify the full `ogr` CLI surface end to end offline.

**Functional Requirements:**
- The system shall implement remote synchronization logic in a dedicated module (`ogr/sync.py`) and expose `ogr sync [--dry-run] [--remote <remote>]` in `ogr/cli.py` (with lazy import inside the `sync` handler so `ogr search` remains unaffected).
- The system shall resolve the remote source from `--remote` when supplied or `settings.rclone_remote` (`RCLONE_REMOTE` from `.env`/environment, default `remote:ogr-data`) and the local destination from `settings.data_dir` (`OGR_DATA_DIR`, default `./data`).
- The system shall validate prerequisites before running `rclone`:
  - Reject empty or whitespace-only remote strings with a clear actionable error and non-zero exit code.
  - Check that `rclone` is installed and discoverable on `PATH` (via `shutil.which("rclone")` and handling `FileNotFoundError`), printing an actionable installation message and exiting non-zero if absent.
  - Ensure `settings.data_dir` exists (`mkdir(parents=True, exist_ok=True)`) before live sync while avoiding filesystem mutations during `--dry-run`.
- The system shall invoke `rclone` strictly via an explicit argument list (`subprocess.run([...], shell=False, check=False)`) — never `shell=True`:
  - Live sync command: `["rclone", "sync", remote, str(settings.data_dir)]`
  - Dry-run preview (`--dry-run`): `["rclone", "sync", remote, str(settings.data_dir), "--dry-run", "-v"]`
- The system shall display the resolved sync direction (`<remote> -> <data_dir>`) and whether `--dry-run` preview mode is active before executing, surface `rclone` status clearly, and exit cleanly:
  - Exit code `0` when `rclone` returns `0`.
  - Concise actionable error message and non-zero exit code matching `rclone`'s return code when `rclone` returns non-zero (explicitly noting partial transfer errors when exit code is `2` vs fatal errors when exit code is `1`, with zero raw Python tracebacks).
- The system shall update `ogr/cli.py` help text and verify `DefaultAskGroup` routes `ogr "question"` to `ask` while preserving `ask`, `chat`, `search`, `sync`, `stats`, and `-h`/`--help`.
- The system shall expand `tests/test_smoke.py` (alongside `tests/test_chat.py` and `tests/test_sync.py`) to verify all CLI commands (`ogr --help`, `ogr "question"`, `ogr ask`, `ogr chat`, `ogr search`, `ogr sync`, `ogr stats`) completely offline.

**Proof Artifacts:**
- Test: Automated tests in `tests/test_sync.py` pass offline using mocked `shutil.which` and `subprocess.run`, demonstrating exact pull argument order (`["rclone", "sync", remote, str(data_dir)]`), `--dry-run` appending `["--dry-run", "-v"]` without creating/modifying local directories, `shell=False`, missing `rclone` handling, blank remote validation, and non-zero `rclone` exit-code handling.
- CLI: `ogr --help` exits with code 0 and lists `ask`, `chat`, `search`, `sync`, and `stats`.
- CLI: `ogr sync --help` exits with code 0 and lists `--dry-run` and `--remote`.
- Test: Full `pytest` suite passes with exit code 0 in an offline environment without cloud API keys, a running Ollama server, or a configured `rclone` remote.

## Non-Goals (Out of Scope)

1. **Push / Bidirectional Sync (`local -> remote`)**: `ogr sync` only pulls updated databases from `<RCLONE_REMOTE>` into local `OGR_DATA_DIR` (`rclone sync <RCLONE_REMOTE> ./data`) as defined in `off-grid-rag.md`; pushing from the on-grid ingestion host remains an explicit operator/cron action outside `ogr sync`.
2. **Automatic `rclone` Remote Configuration or Credential Management**: `ogr sync` relies on the operator's existing `rclone` installation and `rclone.conf`; it will not prompt for cloud storage tokens or store `rclone` secrets in `.env`.
3. **Incremental Token Streaming in `ogr chat`**: Responses render via buffered `rich.markdown.Markdown` consistent with Spec `02` `ogr ask` so headings, tables, and inline citations format cleanly without terminal flicker.
4. **GUI, Web UI, or Daemon Server**: `ogr` remains strictly a CLI-only tool.
5. **Live Ollama or Live Remote CI Dependencies**: Automated verification must run 100% offline with deterministic mocks and pipe inputs.

## Design Considerations

- **Consistent terminal aesthetics:** `ogr chat` reuses `rich.markdown.Markdown` for assistant answers and `rich.panel.Panel` styling matching `ogr search` for mid-chat `/search` results, keeping visual hierarchy familiar across one-off and interactive workflows.
- **Clear prompt & mode visibility:** The REPL prompt should display the active LightRAG mode (e.g., `ogr [hybrid]> `) so operators always know which retrieval mode is active after using `/mode`.
- **Non-destructive defaults & clear sync visibility:** Before running `ogr sync`, printing the exact pull direction (`remote -> local_dir`) and whether `--dry-run` is active reduces the risk of unexpected local overwrites, and recommending `--dry-run` in help text reinforces safe operator habits.

## Repository Standards

Follow the standards established in Specs `01` and `02`:

- **Python & packaging:** Python `>=3.11`, PEP 621 `pyproject.toml`, clean boundary between on-grid `ingest/` and off-grid `ogr/`.
- **Typing & modularity:** `from __future__ import annotations`, frozen dataclasses for structured results/state where appropriate, explicit type annotations, `pathlib.Path` for filesystem paths, and lazy imports inside `ogr/cli.py` command handlers so `ogr search` stays `<50ms` and dependency-light.
- **Configuration discipline:** All paths, hosts, models, and `rclone_remote` flow from `ogr.config.Settings` (`load_settings()`), never hardcoded globals or mutated `os.environ`.
- **Testing:** `pytest` under `tests/` using `tmp_path` and `monkeypatch`, executing 100% offline with zero network calls and no mutations to workspace `data/`, `inbox/`, or the developer's home directory.
- **Git & hygiene:** Never commit `.env`, API keys, `rclone.conf`, chat transcripts containing sensitive queries, or `data/` artifacts.

## Technical Considerations

- **LightRAG 1.5.8 `conversation_history` contract (verified against installed package):** `lightrag.QueryParam` accepts `conversation_history: list[dict[str, str]]` (`[{"role": "user"|"assistant", "content": "..."}]`), forwards those entries directly as `history_messages` to `ogr/rag.py`'s `build_query_llm_func` (which already appends `history_messages` to Ollama's `messages` list), and automatically bypasses LightRAG's history-blind query-answer cache when `conversation_history` is non-empty. Bounding forwarded history (default 6 turn pairs / 12 messages) prevents prompt bloat under `OLLAMA_NUM_CTX=16384` while preserving the full transcript in memory for `/save`.
- **`prompt-toolkit` REPL & testing best practices:**
  - Instantiate `PromptSession` once outside the REPL loop so history navigation and editing buffers persist across turns.
  - Expand `~` explicitly via `Path("~/.ogr_chat_history").expanduser()` before constructing `FileHistory`, and guard history initialization with `OSError` fallback so read-only home directories never break `ogr chat`.
  - Store history outside `data/` because `rclone sync <RCLONE_REMOTE> ./data` deletes untracked files inside `data/`.
  - Design `ogr/chat.py` to accept an optional injected `PromptSession` (or input/output hooks) so unit tests can drive the real `prompt-toolkit` session headlessly via `prompt_toolkit.input.create_pipe_input()` and `prompt_toolkit.output.DummyOutput()` without requiring a TTY.
- **`rclone sync` safety & subprocess best practices:**
  - Always pass arguments as a list to `subprocess.run(..., shell=False)` to eliminate shell-injection risks from remote names or paths containing spaces/special characters.
  - Strictly preserve argument order `rclone sync <SOURCE_REMOTE> <DEST_LOCAL_DATA_DIR>` so `ogr sync` can never accidentally wipe a remote.
  - Append `-v` alongside `--dry-run` so `rclone` logs the exact planned copy/delete operations instead of printing silent success.
  - Interpret standard `rclone` exit codes cleanly (`0` = success, `1` = fatal error, `2` = non-fatal/partial transfer errors, other non-zero = failure).
- **Lazy CLI imports & `DefaultAskGroup`:** Keep `ogr.chat` and `ogr.sync` imported lazily inside their respective Typer command handlers in `ogr/cli.py`. Because `DefaultAskGroup` inspects `self.list_commands(ctx)` dynamically, registering `chat` and `sync` via `@app.command()` automatically prevents `DefaultAskGroup` from misrouting `ogr chat` or `ogr sync` to `ask`.

## Security Considerations

- **Command-injection prevention in `ogr sync`:** `rclone` must always be invoked via `subprocess.run(argv, shell=False)` with list arguments — never string interpolation with `shell=True`.
- **Credential isolation:** `ogr chat` and `ogr sync` must never read, log, or transmit `INGEST_LLM_API_KEY`, and `ogr sync` must never read, print, or commit `rclone.conf` tokens or credentials.
- **Strict off-grid network boundary for `ogr chat`:** `ogr chat` communicates exclusively with the configured local `OLLAMA_HOST` (`http://localhost:11434` by default) for LLM queries and performs zero network calls during `/search`, `/mode`, `/clear`, `/save`, or `/exit`.
- **Safe transcript export (`/save`) & proof artifacts:** Tests must write `/save` transcripts and `FileHistory` exclusively under `tmp_path` so no test artifacts or user history files leak into the repository or developer home directory.

## Success Metrics

1. **Multi-turn context fidelity:** Follow-up turns in `ogr chat` forward prior turns via `QueryParam.conversation_history` (bounded to the configured turn cap) while `/clear` resets history completely.
2. **Zero-LLM mid-chat lookup:** `/search <terms>` inside `ogr chat` queries SQLite FTS5 directly with zero Ollama invocations and zero changes to LightRAG conversation history.
3. **Safe, previewable sync:** `ogr sync --dry-run` invokes `rclone sync <remote> <data_dir> --dry-run -v` with `shell=False` and zero local filesystem mutations; live `ogr sync` invokes `rclone sync <remote> <data_dir>` with clean exit-code reporting.
4. **Preserved CLI routing & speed:** `ogr "question"`, `ogr ask`, `ogr chat`, `ogr search`, `ogr sync`, `ogr stats`, and `ogr --help` all route cleanly, and `ogr search` stays `<50ms` without importing `prompt_toolkit` or `lightrag`.
5. **100% offline test pass rate:** Full `pytest` suite passes with exit code 0 offline with no cloud API keys, no running Ollama server, and no live `rclone` remote.

## Open Questions

1. **Prompt history file configurability:** This spec defaults `prompt-toolkit` line history to `~/.ogr_chat_history` (outside `data/` so `rclone sync` never deletes it). Confirm whether `~/.ogr_chat_history` is sufficient or if an optional `.env` setting (e.g., `OGR_CHAT_HISTORY_FILE`) is desired.
2. **Multi-turn conversation history cap:** This spec caps the LightRAG `conversation_history` window at the most recent 6 turn pairs (12 messages) to stay comfortably within `OLLAMA_NUM_CTX=16384` while preserving the full transcript for `/save`. Confirm whether 6 turns is appropriate or if another default or `.env` override is preferred.
3. **Optional `rclone` safety flags (`--max-delete` / `--backup-dir`):** This spec implements `rclone sync <RCLONE_REMOTE> <data_dir>` plus `--dry-run` preview directly as specified in `off-grid-rag.md`. Confirm whether additional `rclone` safety flags (such as `--max-delete`) should remain out of scope for now or be exposed on `ogr sync`.
