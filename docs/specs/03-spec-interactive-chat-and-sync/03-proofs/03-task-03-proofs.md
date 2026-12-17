# Task 03 Proofs - `ogr chat` In-Session Slash Commands

## Task Summary

This task implemented the full in-session slash-command dispatcher (`handle_slash_command` and `export_transcript`) in `ogr/chat.py`, supporting `/save <path.md>`, `/search <terms>`, `/mode <local|global|hybrid|naive>`, `/clear`, `/exit`, and unknown-command handling, plus offline slash-command and zero-network guard tests in `tests/test_chat.py`.

## What This Task Proves

- `/save <path.md>` expands `~`, creates missing parent directories, writes a UTF-8 Markdown transcript with export timestamp, active mode, and `QUERY_LLM_MODEL` followed by chronological turns, prints the resolved path, and handles missing args or unwritable paths without crashing or leaking `INGEST_LLM_API_KEY`.
- `/search <terms>` runs `ogr.fts.search_fts(..., limit=5)` against the local FTS5 DB, renders Rich panels with `source_file`, `category`, `section_header`, and snippet, makes zero `query_rag` calls, leaves `conversation_history` unchanged, and handles missing terms, missing `fts.db`, and zero matches cleanly.
- `/mode` displays or switches the active query mode (and rejects invalid modes with valid-mode guidance), `/clear` resets both `conversation_history` and the session transcript, `/exit` exits with code 0, and unknown `/...` commands list supported commands without calling the LLM.
- A network-guard test with patched `socket.socket.connect`, `socket.create_connection`, and `urllib.request.urlopen` proves slash commands make zero network calls.

## Evidence Summary

- `.venv/bin/pytest tests/test_chat.py -v` passed all 14 tests in 1.94s offline.

## Artifact: Offline `tests/test_chat.py` slash-command and network-guard suite

**What it proves:** All five slash commands, unknown-command handling, and the strict off-grid network boundary for slash commands pass deterministically offline.

**Why it matters:** Ensures field operators can search FTS5, switch modes, reset context, and export transcripts mid-session without accidental LLM or network calls.

**Command:**

```bash
.venv/bin/pytest tests/test_chat.py -v
```

**Result summary:** All 14 tests passed in 1.94s with exit code 0.

```text
============================= test session starts ==============================
platform linux -- Python 3.12.3, pytest-9.2.0, pluggy-1.7.0 -- /home/nick/git/ogr/.venv/bin/python3
cachedir: .pytest_cache
rootdir: /home/nick/git/ogr
configfile: pyproject.toml
plugins: anyio-4.16.0
collecting ... 
collected 14 items                                                             

tests/test_chat.py::test_chat_banner_and_two_turn_history_forwarding PASSED [  7%]
tests/test_chat.py::test_chat_blank_input_ignored_and_eof_exits_cleanly PASSED [ 14%]
tests/test_chat.py::test_chat_keyboard_interrupt_and_eof_recovery PASSED [ 21%]
tests/test_chat.py::test_chat_error_recovery_keeps_session_alive_and_records_no_partial_turn[exc0] PASSED [ 28%]
tests/test_chat.py::test_chat_error_recovery_keeps_session_alive_and_records_no_partial_turn[exc1] PASSED [ 35%]
tests/test_chat.py::test_chat_error_recovery_keeps_session_alive_and_records_no_partial_turn[exc2] PASSED [ 42%]
tests/test_chat.py::test_chat_error_recovery_keeps_session_alive_and_records_no_partial_turn[exc3] PASSED [ 50%]
tests/test_chat.py::test_chat_history_file_resolves_under_home_outside_data_dir PASSED [ 57%]
tests/test_chat.py::test_chat_history_falls_back_to_in_memory_on_oserror PASSED [ 64%]
tests/test_chat.py::test_cli_chat_invalid_mode_exits_nonzero_without_traceback PASSED [ 71%]
tests/test_chat.py::test_chat_slash_save_exports_markdown_and_handles_errors PASSED [ 78%]
tests/test_chat.py::test_chat_slash_search_uses_fts5_zero_llm_and_handles_edge_cases PASSED [ 85%]
tests/test_chat.py::test_chat_slash_mode_clear_exit_and_unknown PASSED   [ 92%]
tests/test_chat.py::test_chat_slash_commands_make_zero_network_calls PASSED [100%]

============================== 14 passed in 1.94s ==============================
```

## Reviewer Conclusion

Task 3.0 is complete and verified: `/save`, `/search`, `/mode`, `/clear`, `/exit`, unknown-command handling, and zero-network isolation all work as specified.
