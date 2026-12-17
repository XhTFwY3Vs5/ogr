## Relevant Files

| File | Why It Is Relevant |
| --- | --- |
| `pyproject.toml` | Adds `prompt-toolkit>=3.0` to `dependencies` while preserving `requires-python = ">=3.11"`, the optional `docling` extra, and the `dev` pytest extra. |
| `ogr/rag.py` | Extends `aquery_rag` / `query_rag` with keyword-only `conversation_history`, adds history normalization + 6-turn-pair (12-message) bounding helper, and forwards it to `QueryParam(conversation_history=...)`. |
| `ogr/chat.py` | New module: `ChatSession` state (mode, `with_fts`, bounded-history source, transcript), history-file resolution with in-memory fallback, startup banner, REPL loop, slash-command dispatcher, `/save` Markdown export, `/search` FTS5 panels. Accepts an injected `PromptSession` for headless tests. |
| `ogr/sync.py` | New module: remote resolution, preflight validation (blank remote, `rclone` on `PATH`), argv builder, `subprocess.run(argv, shell=False, check=False)` execution, and exit-code → message mapping. |
| `ogr/cli.py` | Registers `chat` and `sync` Typer commands with lazy imports of `ogr.chat` / `ogr.sync`, updates top-level help text, and keeps `DefaultAskGroup` routing intact. |
| `tests/test_rag.py` | New offline tests for `conversation_history` normalization, bounding, forwarding, and unchanged stateless behavior. |
| `tests/test_chat.py` | New offline tests driving a real `PromptSession` via `create_pipe_input()` + `DummyOutput()` with mocked `query_rag`, covering REPL core and every slash command. |
| `tests/test_sync.py` | New offline tests with mocked `shutil.which` / `subprocess.run` covering argv order, `--dry-run`, `shell=False`, preflight failures, and exit codes. |
| `tests/test_smoke.py` | Expanded CLI-surface smoke tests: `--help` lists all commands, routing of `chat`/`sync` (not misrouted to `ask`), and `ogr search` import/perf probe also excluding `prompt_toolkit`, `ogr.chat`, `ogr.sync`. |
| `docs/specs/03-spec-interactive-chat-and-sync/03-proofs/` | Per-task proof artifacts (`03-task-0N-proofs.md`) with captured CLI and pytest output (sanitized, no secrets). |

### Notes

- Place all tests under `tests/` using `pytest`, `tmp_path`, and `monkeypatch`; tests must run 100% offline with no cloud API keys, no Ollama daemon, no `rclone` remote, and no writes to workspace `data/`, `inbox/`, or the real home directory (redirect `HOME` via `monkeypatch.setenv("HOME", str(tmp_path))` in chat tests).
- Run targeted modules with `.venv/bin/pytest tests/test_<name>.py` and the full suite with `.venv/bin/pytest`.
- Follow established conventions from Specs 01/02: `from __future__ import annotations`, frozen dataclasses for immutable results, explicit type annotations, `pathlib.Path`, configuration only via `ogr.config.load_settings()`, lazy heavy imports inside `ogr/cli.py` handlers, and `rich.markup.escape` for any user/exception text printed with markup.
- No repository `AGENTS.md`, `README.md`, `CONTRIBUTING.md`, lint, or CI config exists; conventions derive from `pyproject.toml`, `.gitignore`, `.env.example`, `off-grid-rag.md`, and Spec 01/02 code (standards confidence: low).
- **Resolved Spec 03 Open Question assumptions (non-blocking defaults):**
  1. Prompt history path is fixed at `~/.ogr_chat_history` (via `Path("~/.ogr_chat_history").expanduser()`); no `OGR_CHAT_HISTORY_FILE` `.env` setting in this slice. `ogr/chat.py` exposes the path as a module constant / function parameter so tests can override it.
  2. The forwarded `conversation_history` cap is a module constant `MAX_HISTORY_TURN_PAIRS = 6` (12 messages) in `ogr/rag.py`; no `.env` override in this slice.
  3. `rclone` safety flags (`--max-delete`, `--backup-dir`) remain out of scope; `ogr sync` exposes only `--dry-run` and `--remote`.

## Tasks

### [x] 1.0 Add `prompt-toolkit` Dependency and Bounded Multi-Turn `conversation_history` Forwarding in `ogr/rag.py`

#### 1.0 Proof Artifact(s)

- CLI: `.venv/bin/pip install -e ".[dev]"` completes and `.venv/bin/python -c "import prompt_toolkit; print(prompt_toolkit.__version__)"` exits 0 printing a version `>=3.0`, demonstrating the Unit 1 dependency FR (Python `>=3.11` and optional `docling` extra unchanged in the `pyproject.toml` diff).
- Test: `.venv/bin/pytest tests/test_rag.py` passes offline with mocked LightRAG/Ollama, with new tests asserting (a) `QueryParam.conversation_history` receives normalized `{"role", "content"}` entries, (b) history longer than 6 turn pairs is truncated to the most recent 12 messages, (c) invalid roles/non-string content are rejected or normalized deterministically, and (d) `conversation_history=None`/`[]` yields a `QueryParam` identical to the pre-change stateless call (Unit 1 FRs 2–4).
- Test: Existing `tests/test_rag.py::test_ogr_rag_strict_off_grid_isolation` and `tests/test_smoke.py::test_default_root_and_ask_routing_with_rich_markdown` still pass unchanged, demonstrating stateless `ogr ask` compatibility and zero cloud API usage.

#### 1.0 Tasks

- [x] 1.1 Add `"prompt-toolkit>=3.0"` to `[project].dependencies` in `pyproject.toml`; do not touch `requires-python`, `[project.optional-dependencies]`, or pytest config. Reinstall with `.venv/bin/pip install -e ".[dev]"` and verify `import prompt_toolkit`.
- [x] 1.2 Write failing tests in `tests/test_rag.py` (reuse the existing mocked-LightRAG fixtures/patterns that capture the `QueryParam` passed to `rag.aquery`): history forwarding with 2 messages, truncation of 8 turn pairs (16 messages) to the last 12, normalization/rejection of a bad role (e.g., `"system"`) and non-string content, and `None`/`[]` producing a `QueryParam` whose `conversation_history` equals LightRAG's default (empty list) with all other fields unchanged.
- [x] 1.3 In `ogr/rag.py`, add `MAX_HISTORY_TURN_PAIRS: int = 6` and a pure helper `normalize_conversation_history(history: Sequence[Mapping[str, str]] | None, max_turn_pairs: int = MAX_HISTORY_TURN_PAIRS) -> list[dict[str, str]]` that returns `[]` for `None`/empty, keeps only `role in {"user", "assistant"}` with `str` content (raise `ValueError` for invalid entries — document the chosen behavior in the docstring and test), and slices to the last `2 * max_turn_pairs` messages.
- [x] 1.4 Add keyword-only `conversation_history: Sequence[dict[str, str]] | None = None` to `aquery_rag` and `query_rag`; `query_rag` forwards it to `aquery_rag`; `aquery_rag` builds `QueryParam(mode=..., user_prompt=..., conversation_history=normalized)` only passing the kwarg when non-empty (or always passing `[]`) so stateless calls remain identical. Keep Ollama option forwarding and embedding setup untouched.
- [x] 1.5 Run `.venv/bin/pytest tests/test_rag.py tests/test_smoke.py` and confirm all new and pre-existing tests pass (especially strict off-grid isolation and `ask` routing).
- [x] 1.6 Save CLI + pytest output to `docs/specs/03-spec-interactive-chat-and-sync/03-proofs/03-task-01-proofs.md` and commit (`feat: add prompt-toolkit and bounded multi-turn conversation history to RAG queries`).

### [x] 2.0 Build the `ogr chat` REPL Core (Session, History File, Multi-Turn Queries, Interrupt Handling)

#### 2.0 Proof Artifact(s)

- CLI: `.venv/bin/ogr chat --help` exits 0 and documents `--mode`, `--with-fts`, and the `/save`, `/search`, `/mode`, `/clear`, `/exit` slash commands (Unit 2 CLI FR).
- Test: `.venv/bin/pytest tests/test_chat.py` passes offline driving a real `PromptSession` via `create_pipe_input()` + `DummyOutput()` with mocked `query_rag`, asserting: startup banner shows mode/`--with-fts`/`QUERY_LLM_MODEL`/slash commands; turn 2 receives turn 1's user+assistant messages as `conversation_history`; blank input triggers zero `query_rag` calls; `KeyboardInterrupt` continues the loop; `EOFError` returns exit code 0; `OllamaConnectionError`/`RagStoreNotInitializedError`/generic exceptions print an error, keep the session alive, and record no partial turn; invalid `--mode` exits non-zero without a traceback.
- Test: History-file test asserts `FileHistory` is created under a `tmp_path`-redirected home (never `data/`) and that an unwritable history path falls back to in-memory history without crashing.

#### 2.0 Tasks

- [x] 2.1 Create `tests/test_chat.py` with fixtures: `offline_env` (tmp `OGR_DATA_DIR`, `HOME=tmp_path`, unreachable `OLLAMA_HOST`), a `pipe_session` helper building `PromptSession(input=create_pipe_input(), output=DummyOutput())`, a recording fake `query_rag` (captures `question`, `mode`, `with_fts`, `conversation_history` copies), and a Rich `Console(record=True)` / `capsys` capture for assertions.
- [x] 2.2 Write failing tests for: banner contents; two-turn multi-turn history passing; blank/whitespace input → zero `query_rag` calls; `KeyboardInterrupt` from the session prompt → loop continues (use a fake session whose `prompt()` raises once then returns `/exit`); `EOFError` → `run_chat` returns `0`; each of `OllamaConnectionError`, `RagStoreNotInitializedError`, `RagError`, and `RuntimeError` → error printed, session continues, history/transcript unchanged.
- [x] 2.3 Write failing tests for history-file resolution: default path resolves to `tmp_path/.ogr_chat_history` (not under `OGR_DATA_DIR`); when `FileHistory` construction or parent creation raises `OSError` (monkeypatch), the session falls back to `InMemoryHistory` and prints a one-line warning.
- [x] 2.4 Implement `ogr/chat.py`: `DEFAULT_HISTORY_PATH = Path("~/.ogr_chat_history")`, `build_history(path) -> History` with `expanduser()` + `OSError` fallback, a mutable `ChatState` (active mode, `with_fts`, `history: list[dict[str, str]]`, `transcript: list[Turn]`) where `Turn` is a frozen dataclass (`question`, `answer`, `mode`, `timestamp`), `print_banner(...)`, and `run_chat(*, mode, with_fts, settings, session=None, console=None, query_fn=None) -> int` that creates one `PromptSession` outside the loop (prompt text `ogr [<mode>]> `), handles `KeyboardInterrupt`/`EOFError`/blank input, routes non-slash input to `query_fn(question, mode=..., with_fts=..., conversation_history=state.history, settings=...)`, renders `Markdown(answer)`, and appends user/assistant messages + `Turn` only on success. Import `ogr.rag` lazily inside `run_chat` / default `query_fn`.
- [x] 2.5 In `ogr/cli.py`, add `@app.command() def chat(mode="hybrid" (--mode/-m), with_fts=False (--with-fts))` whose docstring/help lists the five slash commands; validate mode via `validate_query_mode` (print error, `typer.Exit(1)` on `InvalidQueryModeError`), lazily import `ogr.chat.run_chat`, and `raise typer.Exit(code=run_chat(...))`. Add a CLI test for invalid `--mode` exit code and no `Traceback` in output.
- [x] 2.6 Run `.venv/bin/pytest tests/test_chat.py` and `.venv/bin/ogr chat --help`; save outputs to `03-proofs/03-task-02-proofs.md` and commit (`feat: add ogr chat multi-turn REPL with persistent prompt history`).

### [x] 3.0 Implement In-Session Slash Commands (`/save`, `/search`, `/mode`, `/clear`, `/exit`, unknown)

#### 3.0 Proof Artifact(s)

- Test: `.venv/bin/pytest tests/test_chat.py` passes offline with slash-command tests asserting: `/save <tmp_path>/sub/t.md` creates parent dirs and writes a Markdown file whose header contains export timestamp, mode, and model followed by turns in chronological order; `/save` with no path or an unwritable path prints a usage/error hint and the session continues; `/search <terms>` calls `ogr.fts.search_fts` (limit 5) against a seeded `tmp_path` FTS DB, renders `source_file`/`category`/`section_header`, makes zero `query_rag` calls, and leaves `conversation_history` unchanged; `/search` with no terms, missing `fts.db`, or zero hits prints a clean message; `/mode global` changes the mode passed to the next `query_rag` call, `/mode` alone prints the active mode, `/mode bogus` lists valid modes without changing state; `/clear` empties history and transcript (next `query_rag` gets empty history); `/exit` returns exit code 0; `/foo` prints supported commands and makes zero `query_rag` calls.
- Test: A network-guard test (patched `socket.socket.connect` / `urllib.request.urlopen` raising) proves `/search`, `/mode`, `/clear`, `/save`, `/exit` make zero network calls (Security: strict off-grid boundary).

#### 3.0 Tasks

- [x] 3.1 Write failing `/save` tests: after two mocked turns, `/save <tmp_path>/sub/t.md` creates `sub/`, writes UTF-8 Markdown with a header (`# ogr chat transcript`, `Exported:` ISO timestamp, `Mode:`, `Model:` = `settings.query_llm_model`) followed by `## Q1`/answer, `## Q2`/answer in order, and prints the resolved path; `/save` without an argument prints a usage hint; `/save` to a path whose parent is a regular file (or monkeypatched `OSError`) prints an error and the session continues; `~` in the path expands under the redirected `HOME`.
- [x] 3.2 Write failing `/search` tests: seed an FTS DB under `tmp_path` using `ingest.run_ingest.run_ingest(settings, include_rag=False)` with a small corpus (reuse the Spec 01 smoke seed pattern); assert `search_fts` is called with `limit=5`, output includes `source_file`, `category`, `section_header`, and a snippet; `query_rag` call count stays 0 and `state.history` is unchanged; `/search` with no terms prints usage; missing `fts.db` and zero matches each print a distinct clean message.
- [x] 3.3 Write failing `/mode`, `/clear`, `/exit`, and unknown-command tests: `/mode global` then a question → recorded `mode == "global"` and prompt text updates; `/mode` → prints active mode; `/mode bogus` → lists `local, global, hybrid, naive` and mode unchanged; `/clear` after one turn → next question receives `conversation_history == []` and `/save` writes no prior turns; `/exit` → `run_chat` returns 0 with farewell; `/foo` → error listing supported commands, zero `query_rag` calls.
- [x] 3.4 Write the network-guard test: monkeypatch `socket.socket.connect`, `socket.create_connection`, and `urllib.request.urlopen` to raise `AssertionError`, then run a pipe-input script of `/search R-19`, `/mode local`, `/clear`, `/save <tmp>/x.md`, `/exit` and assert exit code 0.
- [x] 3.5 Implement the dispatcher in `ogr/chat.py`: `handle_slash_command(line, state, settings, console) -> bool` (returns `True` to exit) using `line.split(maxsplit=1)`; `/save` → `export_transcript(path, state, settings) -> Path` (expanduser, `mkdir(parents=True, exist_ok=True)`, catch `OSError`); `/search` → `ogr.fts.search_fts(settings.fts_db_path, terms, limit=5)` rendered in `rich.panel.Panel` matching `ogr search` styling (check `fts_db_path.is_file()` first for the missing-DB message); `/mode` → `validate_query_mode`; `/clear` → empty `history` and `transcript`; `/exit` → farewell; unknown → supported-command list. Escape all user text with `rich.markup.escape`.
- [x] 3.6 Run `.venv/bin/pytest tests/test_chat.py`; save output to `03-proofs/03-task-03-proofs.md` and commit (`feat: add ogr chat slash commands for save, search, mode, clear, and exit`).

### [x] 4.0 Implement `ogr sync` (Safe `rclone` Pull with Dry-Run, Preflight, and Exit-Code Handling)

#### 4.0 Proof Artifact(s)

- CLI: `.venv/bin/ogr sync --help` exits 0 and lists `--dry-run` and `--remote`, with help text recommending `--dry-run` first.
- Test: `.venv/bin/pytest tests/test_sync.py` passes offline with mocked `shutil.which` and `subprocess.run`, asserting: live argv is exactly `["rclone", "sync", remote, str(data_dir)]`; dry-run argv is exactly `[..., "--dry-run", "-v"]` and the (nonexistent) `tmp_path` data dir is NOT created; every call uses `shell=False`; `--remote` overrides `settings.rclone_remote`; blank/whitespace remote exits non-zero with an actionable message and no `subprocess.run` call; missing `rclone` (`which` → `None`, and `FileNotFoundError` from `run`) exits non-zero with an install hint; rclone exit codes `1`, `2`, and `3` propagate as the CLI exit code with distinct fatal/partial/failure messages and no traceback; output prints `<remote> -> <data_dir>` and the dry-run indicator; no output contains `INGEST_LLM_API_KEY`.

#### 4.0 Tasks

- [x] 4.1 Create `tests/test_sync.py` with an `offline_env` fixture (tmp `OGR_DATA_DIR` that does not yet exist, `RCLONE_REMOTE=testremote:ogr-data`, sentinel `INGEST_LLM_API_KEY=sk-test-sentinel`), a fake `shutil.which` returning `/usr/bin/rclone`, and a recording fake `subprocess.run` returning `CompletedProcess(args, returncode=N)`.
- [x] 4.2 Write failing unit tests against `ogr.sync`: `build_rclone_argv(remote, data_dir, dry_run)` exact lists for live and dry-run; `run_sync(...)` passes `shell=False` and `check=False`; live run creates `data_dir`; dry-run does not create `data_dir`; blank and whitespace remotes raise/return non-zero before `subprocess.run`; `which → None` and `run` raising `FileNotFoundError` both return non-zero with an install hint mentioning `https://rclone.org/install/`.
- [x] 4.3 Write failing CLI tests via `CliRunner`: `ogr sync` and `ogr sync --dry-run` print `testremote:ogr-data -> <data_dir>` and a dry-run indicator; `--remote other:path` overrides settings; rclone return codes `0/1/2/3` map to CLI exit codes `0/1/2/3` with messages containing "fatal" (1), "partial" (2), and "failed" (3); no `Traceback` and no `sk-test-sentinel` in output; `ogr sync --help` lists `--dry-run` and `--remote`.
- [x] 4.4 Implement `ogr/sync.py`: `SyncError(RuntimeError)`, frozen dataclass `SyncResult(returncode: int, argv: list[str], dry_run: bool)`, `resolve_remote(cli_remote, settings) -> str` (strip; raise `SyncError` if blank), `ensure_rclone_available() -> str` via `shutil.which("rclone")`, `build_rclone_argv(...)`, `run_sync(*, remote, data_dir, dry_run) -> SyncResult` (mkdir only when not dry-run; `subprocess.run(argv, shell=False, check=False)`; map `FileNotFoundError` to `SyncError`), and `describe_exit_code(code) -> str`. Never read or log `rclone.conf` or `INGEST_LLM_API_KEY`.
- [x] 4.5 In `ogr/cli.py`, add `@app.command() def sync(dry_run: bool = --dry-run, remote: str | None = --remote)` with help recommending `ogr sync --dry-run` first; lazily import `ogr.sync`, print direction + dry-run status, call `run_sync`, print success or `describe_exit_code`, catch `SyncError` → red message + `typer.Exit(1)`, and `raise typer.Exit(code=result.returncode)`.
- [x] 4.6 Run `.venv/bin/pytest tests/test_sync.py` and `.venv/bin/ogr sync --help`; save outputs to `03-proofs/03-task-04-proofs.md` and commit (`feat: add ogr sync rclone pull with dry-run preview and preflight checks`).

### [ ] 5.0 Integrate CLI Routing, Preserve `ogr search` Performance, and Expand the Offline Smoke Suite

#### 5.0 Proof Artifact(s)

- CLI: `.venv/bin/ogr --help` exits 0 and lists `ask`, `chat`, `search`, `sync`, and `stats`, with updated top-level help text.
- Test: `.venv/bin/pytest tests/test_smoke.py` passes offline asserting `ogr "question"` routes to `ask`, `ogr chat` and `ogr sync` are NOT misrouted to `ask`, and `ogr search` imports neither `prompt_toolkit` nor `lightrag` (checked via `sys.modules` in a subprocess) while staying under the existing `<50ms` budget.
- Test: `.venv/bin/pytest` (full suite) exits 0 with no cloud API keys, no running Ollama daemon, no configured `rclone` remote, and no writes to workspace `data/`, `inbox/`, or the real home directory; captured output saved to `docs/specs/03-spec-interactive-chat-and-sync/03-proofs/`.

#### 5.0 Tasks

- [ ] 5.1 Update the `typer.Typer(help=...)` string in `ogr/cli.py` to mention `ogr chat` (interactive multi-turn REPL) and `ogr sync` (rclone pull, preview with `--dry-run`).
- [ ] 5.2 Extend `tests/test_smoke.py::test_cli_help_search_and_stats_offline` (or add a sibling test) asserting `ogr --help` lists `ask`, `chat`, `search`, `sync`, `stats`.
- [ ] 5.3 Add routing tests: monkeypatch `ogr.chat.run_chat` and `ogr.sync.run_sync` with recorders; assert `ogr chat --mode local` invokes `run_chat` (not `query_rag`), `ogr sync --dry-run` invokes `run_sync` (not `query_rag`), and `ogr "what is R-19"` still routes to `ask` with mocked `query_rag`.
- [ ] 5.4 Extend the existing `ogr search` subprocess probe in `tests/test_smoke.py` to also assert `prompt_toolkit`, `ogr.chat`, and `ogr.sync` are absent from `sys.modules`, and assert `elapsed_ms < 50.0` (if this proves flaky on the dev machine, record the measured value in the proof file and document the decision rather than silently loosening the threshold).
- [ ] 5.5 Add a hygiene test (or assertion in an existing chat/smoke test) that after running chat + sync tests no `.ogr_chat_history` exists in the real `Path.home()` captured before `HOME` is redirected, and the workspace `data/` directory is not created by the test run.
- [ ] 5.6 Run the full suite offline with `env -u INGEST_LLM_API_KEY OLLAMA_HOST=http://127.0.0.1:1 .venv/bin/pytest -q` and `.venv/bin/ogr --help`; save sanitized outputs to `03-proofs/03-task-05-proofs.md` and commit (`test: expand offline smoke suite for chat and sync CLI surface`).
