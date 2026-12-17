# Task 04 Proofs - `ogr sync` Remote Pull with Dry-Run and Preflight Checks

## Task Summary

This task implemented `ogr/sync.py` (`SyncError`, `SyncResult`, `resolve_remote`, `ensure_rclone_available`, `build_rclone_argv`, `describe_exit_code`, `run_sync`) and registered the lazy-loaded `ogr sync` command in `ogr/cli.py`, along with offline mocked `shutil.which`/`subprocess.run` unit and CLI tests in `tests/test_sync.py`.

## What This Task Proves

- `.venv/bin/ogr sync --help` exits 0, lists `--dry-run` and `--remote`, and recommends running `ogr sync --dry-run` first.
- Live `ogr sync` invokes `["rclone", "sync", remote, str(data_dir)]` with `shell=False, check=False` and creates `data_dir`; `--dry-run` appends `["--dry-run", "-v"]` without creating or mutating `data_dir`.
- `--remote` overrides `settings.rclone_remote`; blank/whitespace remotes fail preflight before `subprocess.run`; missing `rclone` (`shutil.which` → `None` or `FileNotFoundError`) exits non-zero with an install hint (`https://rclone.org/install/`).
- `rclone` exit codes `0`, `1`, `2`, and `3` propagate cleanly with distinct messages (`completed`, `fatal`, `partial`, `failed`), zero Python tracebacks, and zero leakage of `INGEST_LLM_API_KEY`.

## Evidence Summary

- `.venv/bin/pytest tests/test_sync.py -v` passed all 9 tests in 0.33s offline.
- `.venv/bin/ogr sync --help` exited 0 displaying `--dry-run` and `--remote`.

## Artifact: `.venv/bin/ogr sync --help` output

**What it proves:** The `sync` subcommand is registered in `ogr/cli.py` with `--dry-run`, `--remote`, and operator guidance to preview with `--dry-run` first.

**Why it matters:** Reinforces non-destructive operator habits before running a live `rclone sync`.

**Command:**

```bash
.venv/bin/ogr sync --help
```

**Result summary:** Command exited 0 and documented `--dry-run`, `--remote`, and dry-run-first guidance.

```text
 Usage: ogr sync [OPTIONS]                                                      
                                                                                
 Pull updated corpus databases from an rclone remote into local OGR_DATA_DIR.   
                                                                                
 Run `ogr sync --dry-run` first to preview changes before overwriting local     
 data/.                                                                         
                                                                                
╭─ Options ────────────────────────────────────────────────────────────────────╮
│ --dry-run          <bool>  Preview planned sync changes without modifying    │
│                            local files (recommended first).                  │
│ --remote           <str>   Override RCLONE_REMOTE source (e.g.,              │
│                            remote:ogr-data).                                 │
│ --help     -h      <bool>  Show this message and exit.                       │
╰──────────────────────────────────────────────────────────────────────────────╯
```

## Artifact: Offline `tests/test_sync.py` unit and CLI suite

**What it proves:** Exact `rclone` argument order, `shell=False` execution, dry-run non-mutation, preflight validation, exit-code propagation, and credential isolation all work offline.

**Why it matters:** Guarantees `ogr sync` cannot invoke a shell, accidentally reverse `source` and `dest`, or leak credentials.

**Command:**

```bash
.venv/bin/pytest tests/test_sync.py -v
```

**Result summary:** All 9 tests passed in 0.33s with exit code 0.

```text
============================= test session starts ==============================
platform linux -- Python 3.12.3, pytest-9.2.0, pluggy-1.7.0 -- /home/nick/git/ogr/.venv/bin/python3
cachedir: .pytest_cache
rootdir: /home/nick/git/ogr
configfile: pyproject.toml
plugins: anyio-4.16.0
collecting ... 
collected 9 items                                                              

tests/test_sync.py::test_build_rclone_argv_live_and_dry_run PASSED       [ 11%]
tests/test_sync.py::test_run_sync_live_and_dry_run_filesystem_and_subprocess_safety PASSED [ 22%]
tests/test_sync.py::test_sync_preflight_rejects_blank_remote_and_missing_rclone PASSED [ 33%]
tests/test_sync.py::test_cli_sync_help_dry_run_and_remote_override PASSED [ 44%]
tests/test_sync.py::test_cli_sync_propagates_rclone_exit_codes_without_traceback[0-completed] PASSED [ 55%]
tests/test_sync.py::test_cli_sync_propagates_rclone_exit_codes_without_traceback[1-fatal] PASSED [ 66%]
tests/test_sync.py::test_cli_sync_propagates_rclone_exit_codes_without_traceback[2-partial] PASSED [ 77%]
tests/test_sync.py::test_cli_sync_propagates_rclone_exit_codes_without_traceback[3-failed] PASSED [ 88%]
tests/test_sync.py::test_cli_sync_blank_remote_and_missing_rclone_exit_nonzero PASSED [100%]

============================== 9 passed in 0.33s ==============================
```

## Reviewer Conclusion

Task 4.0 is complete and verified: `ogr sync` safely pulls from `<RCLONE_REMOTE>` into `OGR_DATA_DIR` with `--dry-run` preview, preflight checks, and clean exit-code reporting.
