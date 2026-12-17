# 03-audit-interactive-chat-and-sync.md

## Executive Summary

- Overall Status: PASS
- Required Gate Failures: 0
- Flagged Risks: 2

## Gateboard

| Gate | Status | Why it failed (<=10 words) | Exact fix target |
| --- | --- | --- | --- |
| Requirement-to-test traceability | PASS | — | — |
| Proof artifact verifiability | PASS | — | — |
| Repository standards consistency | PASS | — | — |
| Open question resolution | PASS | — | — |
| Regression-risk blind spots | FLAG | `--with-fts` / chat credential isolation not explicitly asserted | `## Tasks > 2.0 > 2.2` |
| Non-goal leakage | PASS | — | — |

Traceability summary: Unit 1 FRs 1–4 → 1.1–1.5; Unit 2 CLI/lazy-import FR → 2.5, 5.4; banner/session/history-file/interrupt/query/error FRs → 2.2–2.4; slash-command + unknown-command FRs → 3.1–3.5; Unit 3 module/remote/preflight/argv/exit-code FRs → 4.2–4.5; help/routing/smoke FRs → 5.2–5.6; Security network boundary → 3.4; sync credential isolation → 4.3. Verified LightRAG 1.5.8 `QueryParam.conversation_history` uses `default_factory=list` and `QueryParam(mode=m) == QueryParam(mode=m, conversation_history=[])`, so sub-task 1.4's stateless-equivalence assertion is sound.

## Standards Evidence Table (Required)

| Source File | Read | Standards Extracted | Conflicts |
| --- | --- | --- | --- |
| `AGENTS.md` | not found | — | none |
| `../AGENTS.md` | not found | — | none |
| `README.md` | not found | — | none |
| `CONTRIBUTING.md` | not found | — | none |
| `.github/` (PR template, workflows) | not found | — | none |
| `.pre-commit-config.yaml` | not found | — | none |
| `pyproject.toml` | yes | Python `>=3.11`; pytest `testpaths = ["tests"]`; `docling` optional, `dev` extra for pytest | none |
| `off-grid-rag.md` | yes | `prompt-toolkit` for chat REPL history; `ogr sync` shells out to `rclone sync <RCLONE_REMOTE> ./data`; `cli.py` exposes `ask, chat, search, sync, stats` | none |
| `.gitignore` | yes | `data/`, `.env`, venvs, and caches never committed | none |
| `.env.example` | yes | `RCLONE_REMOTE=remote:ogr-data`; `QUERY_LLM_MODEL`, `OLLAMA_NUM_CTX=16384` config keys | none |

Standards confidence: **low** (no `AGENTS.md`, `README.md`, `CONTRIBUTING.md`, lint, or CI files; fallback evidence from the sources above plus Spec 01/02 code conventions — same as the Spec 02 audit).

## Findings

### FLAG Findings

1. Happy-path gaps in chat regression coverage
   - Risk: Sub-task 2.2 records `with_fts` but no test asserts `ogr chat --with-fts` forwards `with_fts=True` to `query_rag`. The Security "credential isolation" requirement is only asserted for `ogr sync` (4.3), not for `ogr chat` output.
   - Suggested remediation: Add to 2.2: "assert `--with-fts` forwards `with_fts=True` on every turn" and "with sentinel `INGEST_LLM_API_KEY` set, assert it never appears in chat output or `/save` transcript."
2. Timing-sensitive `<50ms` assertion (5.4)
   - Risk: The existing probe only prints `elapsed_ms`. A hard `< 50.0` assertion could make the full suite flaky on a loaded machine.
   - Suggested remediation: Keep the hard import-absence assertions. Measure first-run timing, then either keep `< 50.0` or record the measured value in the proof file with a documented decision (5.4 already allows this).

## User-Approved Remediation Plan

- Pending approval (FLAG items only; no REQUIRED failures block implementation)
