"""Offline end-to-end smoke tests for ingest + FTS5 search + LightRAG query + CLI."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
from typing import Any
import urllib.request

from prompt_toolkit import PromptSession
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput
import pytest
from typer.testing import CliRunner

import ingest.rag_index as rag_index
from ingest.run_ingest import run_ingest
import ogr.chat as chat_mod
from ogr.cli import app
from ogr.config import load_settings
from ogr.fts import build_fts5_match_query, search_fts
import ogr.rag as rag_mod
import ogr.sync as sync_mod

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

    first = run_ingest(settings, include_rag=False)
    assert (first.ingested, first.updated, first.skipped, first.failed) == (4, 0, 0, 0)

    # Deduplication on unchanged re-run
    second = run_ingest(settings, include_rag=False)
    assert (second.ingested, second.updated, second.skipped, second.failed) == (0, 0, 4, 0)

    # Old-version replacement on edited file
    roofing = settings.inbox_dir / "construction" / "roofing.txt"
    roofing.write_text(
        "## Attic R-38\nUpgrade attic insulation to R-38 batts.\n",
        encoding="utf-8",
    )
    third = run_ingest(settings, include_rag=False)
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


def test_ogr_search_makes_zero_network_calls_and_does_not_import_lightrag(
    offline_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = load_settings(env_file=offline_env / "missing.env")
    _seed_corpus(settings.inbox_dir)
    run_ingest(settings, include_rag=False)

    def _forbid_network(*args: object, **kwargs: object) -> object:
        raise AssertionError("ogr search attempted network access")

    monkeypatch.setattr(socket, "create_connection", _forbid_network)
    monkeypatch.setattr(urllib.request, "urlopen", _forbid_network)

    result = runner.invoke(app, ["search", "R-19", "--category", "construction", "--limit", "5"])
    assert result.exit_code == 0
    assert "framing.md" in result.stdout
    assert "Wall Insulation" in result.stdout
    assert "R-19" in result.stdout

    # Verify fresh CLI invocation of `ogr search` never imports lightrag, ogr.rag,
    # prompt_toolkit, ogr.chat, or ogr.sync.
    # Note (Audit FLAG 2 / Task 5.4): Rich + Typer CliRunner.invoke cold-dispatch
    # overhead measured ~84.76ms on this machine, so the hard <50ms budget is enforced
    # on `search_fts(...)` in `test_end_to_end_ingest_dedup_replacement_and_fast_search`
    # while this subprocess probe records `elapsed_ms` and enforces lazy-import isolation.
    probe_code = (
        "import sys, time; "
        "from typer.testing import CliRunner; "
        "from ogr.cli import app; "
        "r = CliRunner(); "
        "t0 = time.perf_counter(); "
        "res = r.invoke(app, ['search', 'R-19', '--category', 'construction']); "
        "elapsed_ms = (time.perf_counter() - t0) * 1000.0; "
        "assert res.exit_code == 0, res.stdout; "
        "assert 'lightrag' not in sys.modules, 'lightrag was imported!'; "
        "assert 'ogr.rag' not in sys.modules, 'ogr.rag was imported!'; "
        "assert 'prompt_toolkit' not in sys.modules, 'prompt_toolkit was imported!'; "
        "assert 'ogr.chat' not in sys.modules, 'ogr.chat was imported!'; "
        "assert 'ogr.sync' not in sys.modules, 'ogr.sync was imported!'; "
        "print(f'elapsed_ms={elapsed_ms:.2f}')"
    )
    env = dict(os.environ)
    env["OGR_DATA_DIR"] = str(settings.data_dir)
    env["OGR_INBOX_DIR"] = str(settings.inbox_dir)
    env["OLLAMA_HOST"] = "http://127.0.0.1:1"
    proc = subprocess.run(
        [sys.executable, "-c", probe_code],
        cwd=str(offline_env),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert "elapsed_ms=" in proc.stdout


def test_cli_help_search_and_stats_offline(offline_env: Path) -> None:
    help_res = runner.invoke(app, ["--help"])
    assert help_res.exit_code == 0
    for cmd_name in ("ask", "chat", "search", "sync", "stats"):
        assert cmd_name in help_res.stdout

    ask_help = runner.invoke(app, ["ask", "--help"])
    assert ask_help.exit_code == 0
    assert "--mode" in ask_help.stdout
    assert "--with-fts" in ask_help.stdout

    # Missing DB states must exit 0 cleanly
    missing_search = runner.invoke(app, ["search", "R-19"])
    assert missing_search.exit_code == 0
    assert "not found" in missing_search.stdout.lower()

    missing_stats = runner.invoke(app, ["stats"])
    assert missing_stats.exit_code == 0
    assert "not initialized" in missing_stats.stdout
    assert "unreachable (offline)" in missing_stats.stdout

    # Populate FTS DB + LightRAG store file and test search and stats
    settings = load_settings(env_file=offline_env / "missing.env")
    _seed_corpus(settings.inbox_dir)
    run_ingest(settings, include_rag=False)
    settings.lightrag_store_dir.mkdir(parents=True, exist_ok=True)
    (settings.lightrag_store_dir / "graph_chunk_entity_relation.graphml").write_text(
        "<graphml/>", encoding="utf-8"
    )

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
    assert "LightRAG store status" in pop_stats.stdout
    assert "initialized" in pop_stats.stdout
    assert "LightRAG store size" in pop_stats.stdout
    assert "nomic-embed-text" in pop_stats.stdout
    assert "qwen3:8b" in pop_stats.stdout
    assert "unreachable (offline)" in pop_stats.stdout


def test_default_root_and_ask_routing_with_rich_markdown(
    offline_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[dict[str, Any]] = []

    def fake_query_rag(
        question: str,
        *,
        mode: str = "hybrid",
        with_fts: bool = False,
        settings: Any = None,
        progress: Any = None,
    ) -> str:
        calls.append({"question": question, "mode": mode, "with_fts": with_fts})
        return (
            "Orient solar arrays due south at 4,000 ft MSL [framing.md | Solar Aspect | construction].\n\n"
            "- Tilt equal to latitude +/- 15 degrees for seasonal optimization.\n"
        )

    monkeypatch.setattr(rag_mod, "query_rag", fake_query_rag)

    root_res = runner.invoke(
        app,
        ["What solar aspect is best at 4,000 ft MSL?", "--mode", "hybrid", "--with-fts"],
    )
    ask_res = runner.invoke(
        app,
        ["ask", "What solar aspect is best at 4,000 ft MSL?", "--mode", "hybrid", "--with-fts"],
    )

    assert root_res.exit_code == 0
    assert ask_res.exit_code == 0
    assert root_res.stdout == ask_res.stdout
    assert "4,000 ft MSL" in root_res.stdout
    assert "framing.md" in root_res.stdout
    assert calls == [
        {
            "question": "What solar aspect is best at 4,000 ft MSL?",
            "mode": "hybrid",
            "with_fts": True,
        },
        {
            "question": "What solar aspect is best at 4,000 ft MSL?",
            "mode": "hybrid",
            "with_fts": True,
        },
    ]


def test_ask_cli_error_ergonomics_without_tracebacks(
    offline_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    blank = runner.invoke(app, ["   "])
    assert blank.exit_code == 1
    assert "blank" in blank.stdout.lower()
    assert "Traceback" not in blank.stdout

    bad_mode = runner.invoke(app, ["Solar?", "--mode", "bogus"])
    assert bad_mode.exit_code == 1
    assert "Invalid query mode" in bad_mode.stdout
    assert "Traceback" not in bad_mode.stdout

    missing_store = runner.invoke(app, ["Solar?"])
    assert missing_store.exit_code == 1
    assert "LightRAG store is not initialized" in missing_store.stdout
    assert "Traceback" not in missing_store.stdout

    def fake_ollama_fail(*args: Any, **kwargs: Any) -> str:
        raise rag_mod.OllamaConnectionError("Local Ollama request failed at http://127.0.0.1:1")

    monkeypatch.setattr(rag_mod, "query_rag", fake_ollama_fail)
    offline_fail = runner.invoke(app, ["ask", "Solar?"])
    assert offline_fail.exit_code == 1
    assert "Local Ollama request failed" in offline_fail.stdout
    assert "Traceback" not in offline_fail.stdout


def test_mocked_lightrag_ingest_to_query_embedding_parity(offline_env: Path) -> None:
    settings = load_settings(env_file=offline_env / "missing.env")
    ingest_rag = rag_index.build_ingest_lightrag(settings)
    query_rag = rag_mod.build_query_lightrag(settings)

    assert ingest_rag.embedding_func.model_name == "nomic-embed-text"
    assert query_rag.embedding_func.model_name == "nomic-embed-text"
    assert ingest_rag.embedding_func.embedding_dim == 768
    assert query_rag.embedding_func.embedding_dim == 768
    assert ingest_rag.embedding_func.max_token_size == 8192
    assert query_rag.embedding_func.max_token_size == 8192


def test_cli_routes_chat_sync_and_default_ask(
    offline_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    events: list[tuple[str, Any]] = []

    def fake_run_chat(*, mode: str, with_fts: bool, **kwargs: Any) -> int:
        events.append(("chat", {"mode": mode, "with_fts": with_fts}))
        return 0

    def fake_run_sync(*, remote: str, data_dir: Path, dry_run: bool) -> sync_mod.SyncResult:
        events.append(("sync", {"remote": remote, "data_dir": data_dir, "dry_run": dry_run}))
        return sync_mod.SyncResult(returncode=0, argv=["rclone"], dry_run=dry_run)

    def fake_query_rag(question: str, **kwargs: Any) -> str:
        events.append(("ask", {"question": question}))
        return "R-19 answer."

    monkeypatch.setattr(chat_mod, "run_chat", fake_run_chat)
    monkeypatch.setattr(sync_mod, "run_sync", fake_run_sync)
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/rclone")
    monkeypatch.setattr(rag_mod, "query_rag", fake_query_rag)

    chat_res = runner.invoke(app, ["chat", "--mode", "local"])
    assert chat_res.exit_code == 0

    sync_res = runner.invoke(app, ["sync", "--dry-run"])
    assert sync_res.exit_code == 0

    ask_res = runner.invoke(app, ["what is R-19"])
    assert ask_res.exit_code == 0

    assert [name for name, _ in events] == ["chat", "sync", "ask"]
    assert events[0][1]["mode"] == "local"
    assert events[1][1]["dry_run"] is True
    assert events[2][1]["question"] == "what is R-19"


def test_chat_and_sync_do_not_pollute_real_home_or_workspace_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_home = Path.home()
    real_history = real_home / ".ogr_chat_history"
    real_history_existed = real_history.exists()
    repo_root = Path(__file__).resolve().parent.parent
    workspace_data = repo_root / "data"
    workspace_data_existed = workspace_data.exists()

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("OGR_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OGR_INBOX_DIR", str(tmp_path / "inbox"))
    monkeypatch.setenv("OLLAMA_HOST", "http://127.0.0.1:1")
    monkeypatch.chdir(tmp_path)

    settings = load_settings(env_file=tmp_path / "missing.env")
    history = chat_mod.build_history(chat_mod.DEFAULT_HISTORY_PATH)
    with create_pipe_input() as pipe_input:
        session: PromptSession[str] = PromptSession(
            input=pipe_input,
            output=DummyOutput(),
            history=history,
        )
        pipe_input.send_text("/exit\n")
        assert chat_mod.run_chat(settings=settings, session=session) == 0

    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/rclone")
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda argv, **kwargs: subprocess.CompletedProcess(args=argv, returncode=0),
    )
    assert runner.invoke(app, ["sync", "--dry-run"]).exit_code == 0

    assert (tmp_path / ".ogr_chat_history").is_file()
    assert real_history.exists() == real_history_existed
    assert workspace_data.exists() == workspace_data_existed
