"""Interactive multi-turn off-grid research REPL (`ogr chat`)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from prompt_toolkit import PromptSession
from prompt_toolkit.history import FileHistory, History, InMemoryHistory
from rich.console import Console
from rich.markdown import Markdown
from rich.markup import escape
from rich.panel import Panel

from ogr.config import Settings, load_settings

DEFAULT_HISTORY_PATH: Path = Path("~/.ogr_chat_history")
SUPPORTED_SLASH_COMMANDS: tuple[str, ...] = (
    "/save",
    "/search",
    "/mode",
    "/clear",
    "/exit",
)


@dataclass(frozen=True)
class Turn:
    """Single completed question/answer exchange in an interactive session."""

    question: str
    answer: str
    mode: str
    timestamp: str


@dataclass
class ChatState:
    """Mutable state for an active `ogr chat` REPL session."""

    mode: str
    with_fts: bool
    history: list[dict[str, str]] = field(default_factory=list)
    transcript: list[Turn] = field(default_factory=list)


def build_history(
    history_path: Path = DEFAULT_HISTORY_PATH,
    console: Console | None = None,
) -> History:
    """Create persistent FileHistory outside data/, falling back to InMemoryHistory on OSError."""
    expanded = history_path.expanduser()
    try:
        expanded.parent.mkdir(parents=True, exist_ok=True)
        with expanded.open("a", encoding="utf-8"):
            pass
        return FileHistory(str(expanded))
    except OSError as exc:
        if console is not None:
            console.print(
                f"[yellow]Warning: Could not open chat history file "
                f"{escape(str(expanded))} ({escape(str(exc))}); "
                "using in-memory history.[/yellow]"
            )
        return InMemoryHistory()


def print_banner(state: ChatState, settings: Settings, console: Console) -> None:
    """Display the startup banner with active mode, FTS setting, model, and slash commands."""
    fts_label = "enabled" if state.with_fts else "disabled"
    commands_text = " ".join(SUPPORTED_SLASH_COMMANDS)
    body = (
        f"[bold]Mode:[/bold] {escape(state.mode)}  |  "
        f"[bold]--with-fts:[/bold] {fts_label}  |  "
        f"[bold]Model:[/bold] {escape(settings.query_llm_model)}\n"
        f"[bold]Commands:[/bold] {commands_text}"
    )
    console.print(
        Panel(
            body,
            title="OGR Interactive Off-Grid Research Chat",
            title_align="left",
            border_style="cyan",
        )
    )


def export_transcript(
    raw_path: str,
    state: ChatState,
    settings: Settings,
) -> Path:
    """Write the current session transcript to a Markdown file and return its resolved path."""
    target = Path(raw_path).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    exported_at = datetime.now(timezone.utc).isoformat()
    lines: list[str] = [
        "# ogr chat transcript",
        "",
        f"- Exported: {exported_at}",
        f"- Mode: {state.mode}",
        f"- Model: {settings.query_llm_model}",
        "",
    ]
    if not state.transcript:
        lines.append("_No turns recorded in this session._")
        lines.append("")
    else:
        for idx, turn in enumerate(state.transcript, start=1):
            lines.extend(
                [
                    f"## Q{idx}: {turn.question}",
                    "",
                    f"_Mode: {turn.mode} | Timestamp: {turn.timestamp}_",
                    "",
                    turn.answer,
                    "",
                ]
            )
    target.write_text("\n".join(lines), encoding="utf-8")
    return target.resolve()


def _handle_save(arg: str, state: ChatState, settings: Settings, console: Console) -> None:
    if not arg:
        console.print("[yellow]Usage: /save <path.md>[/yellow]")
        return
    try:
        saved = export_transcript(arg, state, settings)
    except OSError as exc:
        console.print(
            f"[red]Failed to save transcript to {escape(arg)}: {escape(str(exc))}[/red]"
        )
        return
    console.print(f"[green]Saved transcript to {escape(str(saved))}[/green]")


def _handle_search(arg: str, settings: Settings, console: Console) -> None:
    if not arg:
        console.print("[yellow]Usage: /search <terms>[/yellow]")
        return
    if not settings.fts_db_path.is_file():
        console.print(
            f"[yellow]FTS5 database not found at {escape(str(settings.fts_db_path))}. "
            "Run `python -m ingest.run_ingest` first.[/yellow]"
        )
        return

    from ogr.fts import search_fts

    results = search_fts(settings.fts_db_path, arg, limit=5)
    if not results:
        console.print(
            f"[yellow]No FTS5 matches found for {escape(repr(arg))}.[/yellow]"
        )
        return

    console.print(
        f"[bold green]Found {len(results)} match(es)[/bold green] "
        f"for {escape(repr(arg))} (zero-LLM FTS5)"
    )
    for idx, item in enumerate(results, start=1):
        header_label = item.section_header if item.section_header else "(no section)"
        title = (
            f"[{idx}] {escape(item.source_file)}  |  "
            f"category: {escape(item.category)}  |  "
            f"section: {escape(header_label)}"
        )
        console.print(
            Panel(
                escape(item.snippet),
                title=title,
                title_align="left",
                border_style="blue",
            )
        )


def _handle_mode(arg: str, state: ChatState, console: Console) -> None:
    if not arg:
        console.print(f"[cyan]Active query mode: {escape(state.mode)}[/cyan]")
        return

    from ogr.rag import InvalidQueryModeError, validate_query_mode

    try:
        state.mode = validate_query_mode(arg)
    except InvalidQueryModeError as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        return
    console.print(f"[green]Switched query mode to {escape(state.mode)}.[/green]")


def handle_slash_command(
    line: str,
    state: ChatState,
    settings: Settings,
    console: Console,
) -> bool:
    """Dispatch an in-session slash command. Returns True when the REPL should exit."""
    parts = line.strip().split(maxsplit=1)
    cmd = parts[0].lower()
    arg = parts[1].strip() if len(parts) > 1 else ""

    if cmd == "/save":
        _handle_save(arg, state, settings, console)
        return False
    if cmd == "/search":
        _handle_search(arg, settings, console)
        return False
    if cmd == "/mode":
        _handle_mode(arg, state, console)
        return False
    if cmd == "/clear":
        state.history.clear()
        state.transcript.clear()
        console.print("[green]Conversation history and transcript cleared.[/green]")
        return False
    if cmd == "/exit":
        console.print("[cyan]Exiting ogr chat.[/cyan]")
        return True

    console.print(
        f"[red]Unknown command {escape(cmd)}. "
        f"Supported commands: {', '.join(SUPPORTED_SLASH_COMMANDS)}[/red]"
    )
    return False


def run_chat(
    *,
    mode: str = "hybrid",
    with_fts: bool = False,
    settings: Settings | None = None,
    history_path: Path = DEFAULT_HISTORY_PATH,
    session: Any | None = None,
    console: Console | None = None,
    query_fn: Callable[..., str] | None = None,
) -> int:
    """Run the interactive multi-turn `ogr chat` REPL and return a process exit code."""
    from ogr.rag import (
        OllamaConnectionError,
        RagError,
        RagStoreNotInitializedError,
        query_rag,
        validate_query_mode,
    )

    out = console if console is not None else Console()
    cfg = settings if settings is not None else load_settings()
    normalized_mode = validate_query_mode(mode)
    state = ChatState(mode=normalized_mode, with_fts=with_fts)
    active_query_fn = query_fn if query_fn is not None else query_rag

    if session is None:
        history = build_history(history_path, console=out)
        active_session: Any = PromptSession(history=history)
    else:
        active_session = session

    print_banner(state, cfg, out)

    while True:
        try:
            raw_line = active_session.prompt(f"ogr [{state.mode}]> ")
        except KeyboardInterrupt:
            out.print()
            continue
        except EOFError:
            out.print("[cyan]Exiting ogr chat.[/cyan]")
            return 0

        line = raw_line.strip()
        if not line:
            continue

        if line.startswith("/"):
            if handle_slash_command(line, state, cfg, out):
                return 0
            continue

        try:
            query_kwargs: dict[str, Any] = {
                "mode": state.mode,
                "with_fts": state.with_fts,
                "conversation_history": list(state.history),
                "settings": cfg,
            }
            if query_fn is None:
                query_kwargs["progress"] = lambda message: out.print(
                    f"[cyan]{escape(message)}[/cyan]"
                )
            answer = active_query_fn(line, **query_kwargs)
        except (
            RagStoreNotInitializedError,
            OllamaConnectionError,
            RagError,
            ValueError,
        ) as exc:
            out.print(f"[red]{escape(str(exc))}[/red]")
            continue
        except Exception as exc:
            out.print(f"[red]Query failed: {escape(str(exc))}[/red]")
            continue

        out.print(Markdown(answer))
        state.history.append({"role": "user", "content": line})
        state.history.append({"role": "assistant", "content": answer})
        state.transcript.append(
            Turn(
                question=line,
                answer=answer,
                mode=state.mode,
                timestamp=datetime.now(timezone.utc).isoformat(),
            )
        )
