"""Safe rclone-backed pull synchronization for Off-Grid RAG (`ogr sync`)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import shutil
import subprocess

from ogr.config import Settings

RCLONE_INSTALL_URL = "https://rclone.org/install/"


class SyncError(RuntimeError):
    """Raised when `ogr sync` preflight checks or binary invocation fails."""


@dataclass(frozen=True)
class SyncResult:
    """Structured result from executing `rclone sync`."""

    returncode: int
    argv: list[str]
    dry_run: bool


def resolve_remote(cli_remote: str | None, settings: Settings) -> str:
    """Resolve and validate the non-blank rclone remote source."""
    raw = cli_remote if cli_remote is not None else settings.rclone_remote
    resolved = raw.strip()
    if not resolved:
        raise SyncError(
            "Rclone remote is blank. Set RCLONE_REMOTE in .env or pass --remote <remote:path>."
        )
    return resolved


def ensure_rclone_available() -> str:
    """Verify `rclone` is installed on PATH and return its resolved binary path."""
    binary = shutil.which("rclone")
    if not binary:
        raise SyncError(
            "`rclone` was not found on PATH. "
            f"Install rclone ({RCLONE_INSTALL_URL}) and configure your remote before running `ogr sync`."
        )
    return binary


def build_rclone_argv(
    remote: str,
    data_dir: Path,
    *,
    dry_run: bool = False,
) -> list[str]:
    """Construct the explicit argument list for pulling `<remote>` into `<data_dir>`."""
    argv = ["rclone", "sync", remote, str(data_dir)]
    if dry_run:
        argv.extend(["--dry-run", "-v"])
    return argv


def describe_exit_code(code: int) -> str:
    """Return a concise, human-readable summary for an `rclone sync` exit code."""
    if code == 0:
        return "Sync completed successfully."
    if code == 1:
        return "rclone reported a fatal error (exit code 1). Check remote/network and rclone.conf."
    if code == 2:
        return "rclone reported partial transfer errors (exit code 2). Some files may not have synced."
    return f"rclone sync failed with exit code {code}."


def run_sync(
    *,
    remote: str,
    data_dir: Path,
    dry_run: bool = False,
) -> SyncResult:
    """Pull updated databases from `remote` into `data_dir` via `rclone sync`."""
    cleaned_remote = remote.strip()
    if not cleaned_remote:
        raise SyncError(
            "Rclone remote is blank. Set RCLONE_REMOTE in .env or pass --remote <remote:path>."
        )
    ensure_rclone_available()

    if not dry_run:
        data_dir.mkdir(parents=True, exist_ok=True)

    argv = build_rclone_argv(cleaned_remote, data_dir, dry_run=dry_run)
    try:
        completed = subprocess.run(argv, shell=False, check=False)
    except FileNotFoundError as exc:
        raise SyncError(
            "`rclone` could not be executed. "
            f"Install rclone ({RCLONE_INSTALL_URL}) and ensure it is on PATH."
        ) from exc

    return SyncResult(
        returncode=int(completed.returncode),
        argv=argv,
        dry_run=dry_run,
    )
