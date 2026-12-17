"""Offline unit and CLI tests for ogr sync (rclone pull)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import shutil
import subprocess
from typing import Any

import pytest
from typer.testing import CliRunner

from ogr.cli import app
from ogr.config import Settings, load_settings
import ogr.sync as sync_mod

runner = CliRunner()
SENTINEL_API_KEY = "sk-test-sentinel"


@pytest.fixture
def offline_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Settings:
    """Configure isolated tmp_path OGR_DATA_DIR (uncreated) and test RCLONE_REMOTE."""
    data_dir = tmp_path / "data"
    inbox_dir = tmp_path / "inbox"
    monkeypatch.setenv("OGR_DATA_DIR", str(data_dir))
    monkeypatch.setenv("OGR_INBOX_DIR", str(inbox_dir))
    monkeypatch.setenv("RCLONE_REMOTE", "testremote:ogr-data")
    monkeypatch.setenv("INGEST_LLM_API_KEY", SENTINEL_API_KEY)
    monkeypatch.chdir(tmp_path)
    return load_settings(env_file=tmp_path / "missing.env")


def _install_fake_rclone(
    monkeypatch: pytest.MonkeyPatch,
    *,
    which_result: str | None = "/usr/bin/rclone",
    returncode: int = 0,
    run_exception: Exception | None = None,
) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(
        shutil, "which", lambda name: which_result if name == "rclone" else None
    )

    def fake_run(
        argv: list[str],
        *,
        shell: bool = True,
        check: bool = True,
        **kwargs: Any,
    ) -> subprocess.CompletedProcess[str]:
        calls.append({"argv": list(argv), "shell": shell, "check": check})
        if run_exception is not None:
            raise run_exception
        return subprocess.CompletedProcess(args=argv, returncode=returncode)

    monkeypatch.setattr(subprocess, "run", fake_run)
    return calls


def test_build_rclone_argv_live_and_dry_run(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    assert sync_mod.build_rclone_argv("testremote:ogr-data", data_dir, dry_run=False) == [
        "rclone",
        "sync",
        "testremote:ogr-data",
        str(data_dir),
    ]
    assert sync_mod.build_rclone_argv("testremote:ogr-data", data_dir, dry_run=True) == [
        "rclone",
        "sync",
        "testremote:ogr-data",
        str(data_dir),
        "--dry-run",
        "-v",
    ]


def test_run_sync_live_and_dry_run_filesystem_and_subprocess_safety(
    offline_env: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _install_fake_rclone(monkeypatch, returncode=0)

    # Dry-run must NOT create nonexistent data_dir
    dry_res = sync_mod.run_sync(
        remote="testremote:ogr-data",
        data_dir=offline_env.data_dir,
        dry_run=True,
    )
    assert dry_res.returncode == 0
    assert dry_res.dry_run is True
    assert not offline_env.data_dir.exists()
    assert calls[0] == {
        "argv": [
            "rclone",
            "sync",
            "testremote:ogr-data",
            str(offline_env.data_dir),
            "--dry-run",
            "-v",
        ],
        "shell": False,
        "check": False,
    }

    # Live run creates data_dir
    live_res = sync_mod.run_sync(
        remote="testremote:ogr-data",
        data_dir=offline_env.data_dir,
        dry_run=False,
    )
    assert live_res.returncode == 0
    assert live_res.dry_run is False
    assert offline_env.data_dir.is_dir()
    assert calls[1] == {
        "argv": ["rclone", "sync", "testremote:ogr-data", str(offline_env.data_dir)],
        "shell": False,
        "check": False,
    }


def test_sync_preflight_rejects_blank_remote_and_missing_rclone(
    offline_env: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _install_fake_rclone(monkeypatch)
    blank_settings = replace(offline_env, rclone_remote="   ")

    with pytest.raises(sync_mod.SyncError, match="remote"):
        sync_mod.resolve_remote(None, blank_settings)
    with pytest.raises(sync_mod.SyncError, match="remote"):
        sync_mod.resolve_remote("   ", offline_env)
    with pytest.raises(sync_mod.SyncError, match="remote"):
        sync_mod.run_sync(remote="   ", data_dir=offline_env.data_dir, dry_run=False)
    assert calls == []

    # Missing rclone via shutil.which -> None
    _install_fake_rclone(monkeypatch, which_result=None)
    with pytest.raises(sync_mod.SyncError, match="https://rclone.org/install/"):
        sync_mod.run_sync(
            remote="testremote:ogr-data", data_dir=offline_env.data_dir, dry_run=True
        )

    # Missing rclone via FileNotFoundError from subprocess.run
    _install_fake_rclone(
        monkeypatch,
        which_result="/usr/bin/rclone",
        run_exception=FileNotFoundError("rclone"),
    )
    with pytest.raises(sync_mod.SyncError, match="https://rclone.org/install/"):
        sync_mod.run_sync(
            remote="testremote:ogr-data", data_dir=offline_env.data_dir, dry_run=True
        )


def test_cli_sync_help_dry_run_and_remote_override(
    offline_env: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    help_res = runner.invoke(app, ["sync", "--help"])
    assert help_res.exit_code == 0
    assert "--dry-run" in help_res.stdout
    assert "--remote" in help_res.stdout

    calls = _install_fake_rclone(monkeypatch, returncode=0)

    dry_res = runner.invoke(app, ["sync", "--dry-run"])
    assert dry_res.exit_code == 0
    normalized_dry = " ".join(dry_res.stdout.split())
    assert f"testremote:ogr-data -> {offline_env.data_dir}" in normalized_dry
    assert "dry-run" in normalized_dry.lower()
    assert not offline_env.data_dir.exists()
    assert SENTINEL_API_KEY not in dry_res.stdout
    assert calls[-1]["argv"] == [
        "rclone",
        "sync",
        "testremote:ogr-data",
        str(offline_env.data_dir),
        "--dry-run",
        "-v",
    ]

    override_res = runner.invoke(app, ["sync", "--remote", "other:path"])
    assert override_res.exit_code == 0
    normalized_override = " ".join(override_res.stdout.split())
    assert f"other:path -> {offline_env.data_dir}" in normalized_override
    assert offline_env.data_dir.is_dir()
    assert SENTINEL_API_KEY not in override_res.stdout
    assert calls[-1]["argv"] == [
        "rclone",
        "sync",
        "other:path",
        str(offline_env.data_dir),
    ]


@pytest.mark.parametrize(
    ("code", "expected_word"),
    [
        (0, "completed"),
        (1, "fatal"),
        (2, "partial"),
        (3, "failed"),
    ],
)
def test_cli_sync_propagates_rclone_exit_codes_without_traceback(
    offline_env: Settings,
    monkeypatch: pytest.MonkeyPatch,
    code: int,
    expected_word: str,
) -> None:
    _install_fake_rclone(monkeypatch, returncode=code)
    res = runner.invoke(app, ["sync"])
    assert res.exit_code == code
    assert expected_word in res.stdout.lower()
    assert "Traceback" not in res.stdout
    assert SENTINEL_API_KEY not in res.stdout


def test_cli_sync_blank_remote_and_missing_rclone_exit_nonzero(
    offline_env: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _install_fake_rclone(monkeypatch, which_result=None)

    blank_res = runner.invoke(app, ["sync", "--remote", "   "])
    assert blank_res.exit_code == 1
    assert "remote" in blank_res.stdout.lower()
    assert "Traceback" not in blank_res.stdout
    assert calls == []

    missing_res = runner.invoke(app, ["sync", "--dry-run"])
    assert missing_res.exit_code == 1
    assert "https://rclone.org/install/" in missing_res.stdout
    assert "Traceback" not in missing_res.stdout
