"""Offline tests for the ogr chat interactive REPL core and slash commands."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from prompt_toolkit import PromptSession
from prompt_toolkit.history import FileHistory, InMemoryHistory
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput
import pytest
from rich.console import Console
from typer.testing import CliRunner

import ogr.chat as chat_mod
from ogr.cli import app
from ogr.config import Settings, load_settings
from ogr.rag import OllamaConnectionError, RagError, RagStoreNotInitializedError

runner = CliRunner()
SENTINEL_API_KEY = "sk-chat-test-sentinel"


@pytest.fixture
def offline_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Settings:
    """Configure isolated tmp_path HOME, data/inbox dirs, and unreachable Ollama."""
    data_dir = tmp_path / "data"
    inbox_dir = tmp_path / "inbox"
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("OGR_DATA_DIR", str(data_dir))
    monkeypatch.setenv("OGR_INBOX_DIR", str(inbox_dir))
    monkeypatch.setenv("OLLAMA_HOST", "http://127.0.0.1:1")
    monkeypatch.setenv("INGEST_LLM_API_KEY", SENTINEL_API_KEY)
    monkeypatch.chdir(tmp_path)
    return load_settings(env_file=tmp_path / "missing.env")


class RecordingQueryFn:
    """Deterministic fake query_rag recording every invocation and history snapshot."""

    def __init__(self, handler: Callable[[str, int], str] | None = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self._handler = handler

    def __call__(
        self,
        question: str,
        *,
        mode: str = "hybrid",
        with_fts: bool = False,
        conversation_history: list[dict[str, str]] | None = None,
        settings: Settings | None = None,
    ) -> str:
        idx = len(self.calls)
        snapshot = [dict(msg) for msg in (conversation_history or [])]
        self.calls.append(
            {
                "question": question,
                "mode": mode,
                "with_fts": with_fts,
                "conversation_history": snapshot,
            }
        )
        if self._handler is not None:
            return self._handler(question, idx)
        return f"Answer #{idx + 1} for: {question}"


def _run_pipe_chat(
    script: str,
    *,
    settings: Settings,
    mode: str = "hybrid",
    with_fts: bool = False,
    history_path: Path | None = None,
    query_fn: Callable[..., str] | None = None,
) -> tuple[int, str, PromptSession[str]]:
    console = Console(record=True, width=120)
    target_history = (
        history_path if history_path is not None else chat_mod.DEFAULT_HISTORY_PATH
    )
    history = chat_mod.build_history(target_history, console=console)
    with create_pipe_input() as pipe_input:
        session: PromptSession[str] = PromptSession(
            input=pipe_input,
            output=DummyOutput(),
            history=history,
        )
        pipe_input.send_text(script)
        exit_code = chat_mod.run_chat(
            mode=mode,
            with_fts=with_fts,
            settings=settings,
            history_path=target_history,
            session=session,
            console=console,
            query_fn=query_fn,
        )
    return exit_code, console.export_text(), session


def test_chat_banner_and_two_turn_history_forwarding(offline_env: Settings) -> None:
    recorder = RecordingQueryFn()
    exit_code, output, _ = _run_pipe_chat(
        "What is R-19?\nWhere is it used?\n/exit\n",
        settings=offline_env,
        mode="hybrid",
        with_fts=True,
        query_fn=recorder,
    )

    assert exit_code == 0
    assert "hybrid" in output
    assert "with-fts" in output.lower() or "--with-fts" in output.lower()
    assert offline_env.query_llm_model in output
    for cmd in ("/save", "/search", "/mode", "/clear", "/exit"):
        assert cmd in output
    assert SENTINEL_API_KEY not in output

    assert len(recorder.calls) == 2
    assert recorder.calls[0]["question"] == "What is R-19?"
    assert recorder.calls[0]["mode"] == "hybrid"
    assert recorder.calls[0]["with_fts"] is True
    assert recorder.calls[0]["conversation_history"] == []

    assert recorder.calls[1]["question"] == "Where is it used?"
    assert recorder.calls[1]["with_fts"] is True
    assert recorder.calls[1]["conversation_history"] == [
        {"role": "user", "content": "What is R-19?"},
        {"role": "assistant", "content": "Answer #1 for: What is R-19?"},
    ]
    assert "Answer #1 for: What is R-19?" in output
    assert "Answer #2 for: Where is it used?" in output


def test_chat_blank_input_ignored_and_eof_exits_cleanly(offline_env: Settings) -> None:
    recorder = RecordingQueryFn()
    exit_code, output, _ = _run_pipe_chat(
        "   \n\t\n\x04",
        settings=offline_env,
        query_fn=recorder,
    )

    assert exit_code == 0
    assert recorder.calls == []
    assert "Traceback" not in output


def test_chat_keyboard_interrupt_and_eof_recovery(offline_env: Settings) -> None:
    prompts: list[str] = []

    class FakeSession:
        def __init__(self) -> None:
            self._step = 0

        def prompt(self, message: str) -> str:
            prompts.append(message)
            self._step += 1
            if self._step == 1:
                raise KeyboardInterrupt
            if self._step == 2:
                return "Solar aspect?"
            raise EOFError

    recorder = RecordingQueryFn()
    console = Console(record=True, width=120)
    exit_code = chat_mod.run_chat(
        mode="local",
        with_fts=False,
        settings=offline_env,
        session=FakeSession(),
        console=console,
        query_fn=recorder,
    )
    output = console.export_text()

    assert exit_code == 0
    assert prompts == ["ogr [local]> ", "ogr [local]> ", "ogr [local]> "]
    assert len(recorder.calls) == 1
    assert recorder.calls[0]["with_fts"] is False
    assert "Answer #1 for: Solar aspect?" in output


@pytest.mark.parametrize(
    "exc",
    [
        OllamaConnectionError("Local Ollama request failed at http://127.0.0.1:1"),
        RagStoreNotInitializedError("LightRAG store is not initialized"),
        RagError("Generic RAG failure"),
        RuntimeError("Unexpected query failure"),
    ],
)
def test_chat_error_recovery_keeps_session_alive_and_records_no_partial_turn(
    offline_env: Settings, exc: Exception
) -> None:
    def flaky_handler(question: str, idx: int) -> str:
        if idx == 0:
            raise exc
        return "Recovered answer."

    recorder = RecordingQueryFn(handler=flaky_handler)
    exit_code, output, _ = _run_pipe_chat(
        "Failing question\nFollow-up question\n/exit\n",
        settings=offline_env,
        query_fn=recorder,
    )

    assert exit_code == 0
    assert str(exc) in output
    assert "Traceback" not in output
    assert len(recorder.calls) == 2
    # Failed turn 1 must NOT be appended to history
    assert recorder.calls[1]["conversation_history"] == []
    assert "Recovered answer." in output


def test_chat_history_file_resolves_under_home_outside_data_dir(
    offline_env: Settings, tmp_path: Path
) -> None:
    recorder = RecordingQueryFn()
    exit_code, _, session = _run_pipe_chat(
        "First prompt\n/exit\n",
        settings=offline_env,
        query_fn=recorder,
    )

    expected_history = tmp_path / ".ogr_chat_history"
    assert exit_code == 0
    assert isinstance(session.history, FileHistory)
    assert expected_history.is_file()
    assert not (offline_env.data_dir / ".ogr_chat_history").exists()
    assert "First prompt" in expected_history.read_text(encoding="utf-8")


def test_chat_history_falls_back_to_in_memory_on_oserror(
    offline_env: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    console = Console(record=True, width=120)
    blocker = tmp_path / "not_a_dir"
    blocker.write_text("file", encoding="utf-8")

    fallback_from_file = chat_mod.build_history(blocker / "history", console=console)
    assert isinstance(fallback_from_file, InMemoryHistory)
    assert "warning" in console.export_text().lower()

    def failing_file_history(*args: Any, **kwargs: Any) -> FileHistory:
        raise OSError("permission denied")

    monkeypatch.setattr(chat_mod, "FileHistory", failing_file_history)
    console2 = Console(record=True, width=120)
    fallback_from_patch = chat_mod.build_history(
        tmp_path / ".ogr_chat_history", console=console2
    )
    assert isinstance(fallback_from_patch, InMemoryHistory)
    assert "permission denied" in console2.export_text()


def test_cli_chat_invalid_mode_exits_nonzero_without_traceback(
    offline_env: Settings,
) -> None:
    res = runner.invoke(app, ["chat", "--mode", "bogus"])
    assert res.exit_code == 1
    assert "Invalid query mode" in res.stdout
    assert "Traceback" not in res.stdout
