"""Typer + Rich CLI entry point for Off-Grid RAG (`ogr`)."""

from __future__ import annotations

from pathlib import Path
import sqlite3
import time
import urllib.error
import urllib.request

from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table
import typer

from ogr.config import load_settings
from ogr.fts import search_fts

app = typer.Typer(
    name="ogr",
    help="Off-Grid RAG CLI: zero-LLM keyword search and local diagnostics.",
    no_args_is_help=True,
)
console = Console()


def _read_db_counts(db_path: Path) -> tuple[int, int]:
    if not db_path.is_file():
        return (0, 0)
    conn = sqlite3.connect(str(db_path))
    try:
        doc_count = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
        chunk_count = conn.execute("SELECT COUNT(*) FROM chunks_fts").fetchone()[0]
        return (int(doc_count), int(chunk_count))
    except sqlite3.Error:
        return (0, 0)
    finally:
        conn.close()


def _directory_size_bytes(path: Path) -> int:
    if not path.exists():
        return 0
    if path.is_file():
        return path.stat().st_size
    total = 0
    for item in path.rglob("*"):
        if item.is_file():
            try:
                total += item.stat().st_size
            except OSError:
                pass
    return total


def _format_bytes(num_bytes: int) -> str:
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024.0 or unit == "GB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024.0
    return f"{num_bytes} B"


def _check_ollama_reachable(ollama_host: str, timeout: float = 1.5) -> bool:
    url = f"{ollama_host.rstrip('/')}/api/tags"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return 200 <= getattr(resp, "status", 200) < 400
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return False


@app.command()
def search(
    query: str = typer.Argument(..., help="Exact keyword query to search in FTS5."),
    limit: int = typer.Option(5, "--limit", "-n", min=1, help="Maximum results to display."),
    category: str | None = typer.Option(
        None, "--category", "-c", help="Filter results to a specific category."
    ),
) -> None:
    """Run an off-grid, zero-LLM SQLite FTS5 keyword search."""
    if not query.strip():
        console.print("[yellow]Query is blank. Provide one or more keywords to search.[/yellow]")
        raise typer.Exit(code=0)

    settings = load_settings()
    if not settings.fts_db_path.is_file():
        console.print(
            f"[yellow]FTS5 database not found at {escape(str(settings.fts_db_path))}. "
            "Run `python -m ingest.run_ingest` first.[/yellow]"
        )
        raise typer.Exit(code=0)

    start = time.perf_counter()
    results = search_fts(
        settings.fts_db_path,
        query=query,
        limit=limit,
        category=category,
    )
    elapsed_ms = (time.perf_counter() - start) * 1000.0

    if not results:
        console.print(
            f"[yellow]No FTS5 matches found for {escape(repr(query))} ({elapsed_ms:.1f} ms).[/yellow]"
        )
        raise typer.Exit(code=0)

    console.print(
        f"[bold green]Found {len(results)} match(es)[/bold green] "
        f"for {escape(repr(query))} in [cyan]{elapsed_ms:.2f} ms[/cyan]"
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


@app.command()
def stats() -> None:
    """Display corpus statistics, configured models, and Ollama reachability."""
    settings = load_settings()
    doc_count, chunk_count = _read_db_counts(settings.fts_db_path)
    fts_size = settings.fts_db_path.stat().st_size if settings.fts_db_path.is_file() else 0
    data_size = _directory_size_bytes(settings.data_dir)
    reachable = _check_ollama_reachable(settings.ollama_host, timeout=1.5)
    reachability_label = (
        "[green]reachable[/green]" if reachable else "[yellow]unreachable (offline)[/yellow]"
    )

    table = Table(title="OGR Corpus & Environment Diagnostics")
    table.add_column("Metric", style="bold cyan")
    table.add_column("Value")

    table.add_row("Indexed documents", str(doc_count))
    table.add_row("FTS5 chunks", str(chunk_count))
    table.add_row("FTS5 DB path", escape(str(settings.fts_db_path)))
    table.add_row("FTS5 DB size", _format_bytes(fts_size))
    table.add_row("Data directory size", _format_bytes(data_size))
    table.add_row("EMBED_MODEL", escape(settings.embed_model))
    table.add_row("QUERY_LLM_MODEL", escape(settings.query_llm_model))
    table.add_row("OLLAMA_HOST", escape(settings.ollama_host))
    table.add_row("Ollama reachability", reachability_label)

    console.print(table)


if __name__ == "__main__":
    app()
