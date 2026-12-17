"""Typer + Rich CLI entry point for Off-Grid RAG (`ogr`)."""

from __future__ import annotations

import typer

app = typer.Typer(
    name="ogr",
    help="Off-Grid RAG CLI: zero-LLM keyword search and local diagnostics.",
    no_args_is_help=True,
)


@app.command()
def search(
    query: str = typer.Argument(..., help="Exact keyword query to search in FTS5."),
    limit: int = typer.Option(5, "--limit", "-n", min=1, help="Maximum results to display."),
    category: str | None = typer.Option(
        None, "--category", "-c", help="Filter results to a specific category."
    ),
) -> None:
    """Run an off-grid, zero-LLM SQLite FTS5 keyword search."""
    typer.echo(f"search stub: query={query!r}, limit={limit}, category={category!r}")


@app.command()
def stats() -> None:
    """Display corpus statistics, configured models, and Ollama reachability."""
    typer.echo("stats stub")


if __name__ == "__main__":
    app()
