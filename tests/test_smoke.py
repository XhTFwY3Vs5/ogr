"""Offline end-to-end smoke tests for ingest + FTS5 search + CLI."""

from __future__ import annotations

from pathlib import Path
import socket
import time
import urllib.request

import pytest
from typer.testing import CliRunner

from ingest.run_ingest import run_ingest
from ogr.cli import app
from ogr.config import load_settings
from ogr.fts import build_fts5_match_query, search_fts

runner = CliRunner()


@pytest.fixture
def offline_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Configure isolated tmp_path data/inbox dirs and unreachable offline Ollama."""
    data_dir = tmp_path / "data"
    inbox_dir = tmp_path / "inbox"
    monkeypatch.setenv("OGR_DATA_DIR", str(data_dir))
    monkeypatch.setenv("OGR_INBOX_DIR", str(inbox_dir))
    monkeypatch.setenv("OLLAMA_HOST", "http://127.0.0.1:1")
    monkeypatch.delenv("INGEST_LLM_API_KEY", raising=False)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _seed_corpus(inbox_dir: Path) -> None:
    (inbox_dir / "construction").mkdir(parents=True, exist_ok=True)
    (inbox_dir / "medical").mkdir(parents=True, exist_ok=True)

    (inbox_dir / "construction" / "framing.md").write_text(
        "## Wall Insulation\nUse R-19 fiberglass batts in 2x6 cavities.\n\n"
        "## Electrical Branch\nRun 12-AWG copper wire on 20A circuits.\n\n"
        "## Solar Aspect\nAt 4,000 ft MSL, orient collector array due south.\n",
        encoding="utf-8",
    )
    (inbox_dir / "construction" / "roofing.txt").write_text(
        "## Attic R-19\nAdd R-19 over existing joists for supplemental insulation.\n",
        encoding="utf-8",
    )
    (inbox_dir / "medical" / "triage.md").write_text(
        "## Hypothermia\nReplace wet layers and warm core gradually.\n",
        encoding="utf-8",
    )
    (inbox_dir / "readme.txt").write_text(
        "General off-grid field kit inventory.\n",
        encoding="utf-8",
    )


def test_build_fts5_match_query_escapes_technical_terms_and_operators() -> None:
    assert build_fts5_match_query("   ") == ""
    assert build_fts5_match_query("R-19") == '"R-19"'
    assert build_fts5_match_query('12-AWG "copper"') == '"12-AWG" """copper"""'
    assert build_fts5_match_query("NOT OR *") == '"NOT" "OR" "*"'


def test_end_to_end_ingest_dedup_replacement_and_fast_search(offline_env: Path) -> None:
    settings = load_settings(env_file=offline_env / "missing.env")
    _seed_corpus(settings.inbox_dir)

    first = run_ingest(settings)
    assert (first.ingested, first.updated, first.skipped, first.failed) == (4, 0, 0, 0)

    # Deduplication on unchanged re-run
    second = run_ingest(settings)
    assert (second.ingested, second.updated, second.skipped, second.failed) == (0, 0, 4, 0)

    # Old-version replacement on edited file
    roofing = settings.inbox_dir / "construction" / "roofing.txt"
    roofing.write_text(
        "## Attic R-38\nUpgrade attic insulation to R-38 batts.\n",
        encoding="utf-8",
    )
    third = run_ingest(settings)
    assert (third.ingested, third.updated, third.skipped, third.failed) == (0, 1, 3, 0)

    # Technical queries & FTS5 operators must not raise syntax errors
    for query in ("R-19", "12-AWG", "4,000 ft MSL", "NOT OR *"):
        hits = search_fts(settings.fts_db_path, query, limit=5)
        assert isinstance(hits, list)

    start = time.perf_counter()
    r19_hits = search_fts(settings.fts_db_path, "R-19", limit=1, category="construction")
    elapsed_ms = (time.perf_counter() - start) * 1000.0

    assert len(r19_hits) == 1
    assert r19_hits[0].source_file == "framing.md"
    assert r19_hits[0].category == "construction"
    assert r19_hits[0].section_header == "Wall Insulation"
    assert "R-19" in r19_hits[0].snippet
    assert elapsed_ms < 50.0


def test_ogr_search_makes_zero_network_calls(
    offline_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = load_settings(env_file=offline_env / "missing.env")
    _seed_corpus(settings.inbox_dir)
    run_ingest(settings)

    def _forbid_network(*args: object, **kwargs: object) -> object:
        raise AssertionError("ogr search attempted network access")

    monkeypatch.setattr(socket, "create_connection", _forbid_network)
    monkeypatch.setattr(urllib.request, "urlopen", _forbid_network)

    result = runner.invoke(app, ["search", "R-19", "--category", "construction", "--limit", "5"])
    assert result.exit_code == 0
    assert "framing.md" in result.stdout
    assert "Wall Insulation" in result.stdout
    assert "R-19" in result.stdout


def test_cli_help_search_and_stats_offline(offline_env: Path) -> None:
    help_res = runner.invoke(app, ["--help"])
    assert help_res.exit_code == 0
    assert "search" in help_res.stdout
    assert "stats" in help_res.stdout

    # Missing DB states must exit 0 cleanly
    missing_search = runner.invoke(app, ["search", "R-19"])
    assert missing_search.exit_code == 0
    assert "not found" in missing_search.stdout.lower()

    missing_stats = runner.invoke(app, ["stats"])
    assert missing_stats.exit_code == 0
    assert "unreachable (offline)" in missing_stats.stdout

    # Populate DB and test search (hit, zero-hit, blank) and stats
    settings = load_settings(env_file=offline_env / "missing.env")
    _seed_corpus(settings.inbox_dir)
    run_ingest(settings)

    blank_res = runner.invoke(app, ["search", "   "])
    assert blank_res.exit_code == 0
    assert "blank" in blank_res.stdout.lower()

    miss_res = runner.invoke(app, ["search", "nonexistent_token_xyz"])
    assert miss_res.exit_code == 0
    assert "no fts5 matches" in miss_res.stdout.lower()

    hit_res = runner.invoke(app, ["search", "12-AWG", "--category", "construction"])
    assert hit_res.exit_code == 0
    assert "framing.md" in hit_res.stdout
    assert "Electrical Branch" in hit_res.stdout

    pop_stats = runner.invoke(app, ["stats"])
    assert pop_stats.exit_code == 0
    assert "4" in pop_stats.stdout
    assert "nomic-embed-text" in pop_stats.stdout
    assert "qwen3:8b" in pop_stats.stdout
    assert "unreachable (offline)" in pop_stats.stdout
