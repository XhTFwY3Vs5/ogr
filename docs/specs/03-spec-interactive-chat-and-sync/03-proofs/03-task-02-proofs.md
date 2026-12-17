# Task 02 Proofs - `ogr chat` Multi-Turn REPL Core and Persistent History

## Task Summary

This task implemented `ogr/chat.py` (`Turn`, `ChatState`, `build_history`, `print_banner`, `run_chat`) and registered the lazy-loaded `ogr chat` command in `ogr/cli.py`, along with offline headless `PromptSession` tests in `tests/test_chat.py`.

## What This Task Proves

- `.venv/bin/ogr chat --help` exits 0 and documents `--mode`, `--with-fts`, and all five slash commands (`/save`, `/search`, `/mode`, `/clear`, `/exit`).
- `ogr chat` renders a startup banner showing active mode, `--with-fts` state, `QUERY_LLM_MODEL`, and available slash commands without leaking `INGEST_LLM_API_KEY`.
- Multi-turn queries forward prior user/assistant turns via `conversation_history` and forward `--with-fts` on every turn.
- Blank input, `KeyboardInterrupt`, `EOFError`, `OllamaConnectionError`, `RagStoreNotInitializedError`, `RagError`, `RuntimeError`, and invalid `--mode` are all handled cleanly without tracebacks or partial history corruption.
- Persistent `FileHistory` defaults to `~/.ogr_chat_history` (outside `data/`) and falls back to `InMemoryHistory` on `OSError`.

## Evidence Summary

- `.venv/bin/pytest tests/test_chat.py -v` passed all 10 tests in 1.29s offline using `create_pipe_input()` + `DummyOutput()` and mocked `query_rag`.
- `.venv/bin/ogr chat --help` exited 0 with `--mode`, `--with-fts`, and slash-command help text.

## Artifact: `.venv/bin/ogr chat --help` output

**What it proves:** The `chat` subcommand is registered in `ogr/cli.py` with `--mode`/`-m`, `--with-fts`, and slash-command documentation.

**Why it matters:** Confirms operators can discover `ogr chat` options and slash commands from CLI help.

**Command:**

```bash
.venv/bin/ogr chat --help
```

**Result summary:** Command exited 0 and displayed `--mode`, `--with-fts`, and all five slash commands.

```text
 Usage: ogr chat [OPTIONS]                                                      
                                                                                
 Start an interactive multi-turn off-grid research REPL.                        
                                                                                
 Supports in-session slash commands: /save <path.md>, /search <terms>,          
 /mode <local|global|hybrid|naive>, /clear, and /exit.                          
                                                                                
╭─ Options ────────────────────────────────────────────────────────────────────╮
│ --mode      -m      <str>   Initial LightRAG query mode: local, global,      │
│                             hybrid, or naive.                                │
│                             [default: hybrid]                                │
│ --with-fts          <bool>  Inject top-3 SQLite FTS5 verbatim matches as     │
│                             reference context on each turn.                  │
│ --help      -h      <bool>  Show this message and exit.                      │
╰──────────────────────────────────────────────────────────────────────────────╯
```

## Artifact: Offline `tests/test_chat.py` REPL core suite

**What it proves:** Headless `PromptSession` execution, multi-turn history forwarding, `--with-fts` forwarding, `KeyboardInterrupt`/`EOFError`/blank-line handling, query error recovery, `FileHistory` placement and `OSError` fallback, and invalid `--mode` CLI exit all work offline.

**Why it matters:** Proves the REPL core is resilient and deterministic without a TTY, Ollama server, or cloud API keys.

**Command:**

```bash
.venv/bin/pytest tests/test_chat.py -v
```

**Result summary:** All 10 tests passed in 1.29s with exit code 0.

```text
============================= test session starts ==============================
platform linux -- Python 3.12.3, pytest-9.2.0, pluggy-1.7.0 -- /home/nick/git/ogr/.venv/bin/python3
cachedir: .pytest_cache
rootdir: /home/nick/git/ogr
configfile: pyproject.toml
plugins: anyio-4.16.0
collecting ... 
collected 10 items                                                             

tests/test_chat.py::test_chat_banner_and_two_turn_history_forwarding PASSED [ 10%]
tests/test_chat.py::test_chat_blank_input_ignored_and_eof_exits_cleanly PASSED [ 20%]
tests/test_chat.py::test_chat_keyboard_interrupt_and_eof_recovery PASSED [ 30%]
tests/test_chat.py::test_chat_error_recovery_keeps_session_alive_and_records_no_partial_turn[exc0] PASSED [ 40%]
tests/test_chat.py::test_chat_error_recovery_keeps_session_alive_and_records_no_partial_turn[exc1] PASSED [ 50%]
tests/test_chat.py::test_chat_error_recovery_keeps_session_alive_and_records_no_partial_turn[exc2] PASSED [ 60%]
tests/test_chat.py::test_chat_error_recovery_keeps_session_alive_and_records_no_partial_turn[exc3] PASSED [ 70%]
tests/test_chat.py::test_chat_history_file_resolves_under_home_outside_data_dir PASSED [ 80%]
tests/test_chat.py::test_chat_history_falls_back_to_in_memory_on_oserror PASSED [ 90%]
tests/test_chat.py::test_cli_chat_invalid_mode_exits_nonzero_without_traceback PASSED [100%]

============================== 10 passed in 1.29s ==============================
```

## Reviewer Conclusion

Task 2.0 is complete and verified: the `ogr chat` REPL core, persistent history with safe fallback, and CLI integration are all working and covered offline.
