# Task 02 Proofs - Multi-Format Document Parser and Provenance-Tagged Normalization

## Task Summary

This task implemented `ingest/parser.py` to convert `.txt`, `.md`, `.pdf`, `.html`/`.htm`, and `.docx` files into UTF-8 Markdown with deterministic 12-hex-character SHA-256 `doc_id` prefixes, subfolder-based `category` inference (defaulting to `general`), path-traversal-safe output filenames, and standardized YAML provenance frontmatter.

## What This Task Proves

- All 5 supported document formats (`.txt`, `.md`, `.pdf`, `.html`/`.htm`, `.docx`) convert cleanly to UTF-8 Markdown while preserving headings and tables and stripping `<script>`/`<style>` tags from HTML.
- Output files are written to `data/sources/<doc_id>_<sanitized_name>.md` with valid YAML frontmatter (`source_file`, `doc_id`, ISO-8601 UTC `ingested_at`, `category`) and path-traversal confinement.
- Category inference maps top-level `inbox/` subfolders (e.g., `medical`, `construction`) and falls back to `general` for root-level files.

## Evidence Summary

- An offline 5-format normalization demo in `/tmp` produced `<doc_id>_<sanitized_name>.md` files with valid YAML frontmatter for `.txt`, `.md`, `.html`, `.docx`, and `.pdf`.
- `.venv/bin/pytest tests/test_parser.py -v` passed all 6 parser unit tests.
- `.venv/bin/pytest -v` passed all 10 unit tests across `test_config.py` and `test_parser.py`.

## Artifact: Multi-format normalization demo output

**What it proves:** `normalize_document` converts all 5 formats to `<doc_id>_<sanitized_name>.md` with deterministic `doc_id`, inferred `category`, and YAML frontmatter.

**Why it matters:** Demonstrates end-to-end normalization behavior on real `.txt`, `.md`, `.html`, `.docx`, and `.pdf` files before FTS5 indexing.

**Command:**

```bash
.venv/bin/python - << 'EOF'
# Creates sample .txt, .md, .html, .docx, and .pdf fixtures in a temp dir and runs normalize_document()
EOF
```

**Result summary:** All 5 formats normalized with 12-hex-char `doc_id` prefixes, inferred categories (`construction`, `medical`, `general`), and YAML frontmatter headers.

```text
insulation.docx -> 80ea0f5a7dcb_insulation.md [category=construction, doc_id=80ea0f5a7dcb]
---
source_file: insulation.docx
doc_id: 80ea0f5a7dcb
ingested_at: "2026-12-17T12:43:32Z"
category: construction
---
solar.pdf -> 41b5d00bc7f4_solar.md [category=construction, doc_id=41b5d00bc7f4]
---
source_file: solar.pdf
doc_id: 41b5d00bc7f4
ingested_at: "2026-12-17T12:43:32Z"
category: construction
---
wiring.md -> ddc9449c4b4b_wiring.md [category=construction, doc_id=ddc9449c4b4b]
---
source_file: wiring.md
doc_id: ddc9449c4b4b
ingested_at: "2026-12-17T12:43:32Z"
category: construction
---
water.html -> 8015f919f87b_water.md [category=medical, doc_id=8015f919f87b]
---
source_file: water.html
doc_id: 8015f919f87b
ingested_at: "2026-12-17T12:43:32Z"
category: medical
---
notes.txt -> 9062ee5722d2_notes.md [category=general, doc_id=9062ee5722d2]
---
source_file: notes.txt
doc_id: 9062ee5722d2
ingested_at: "2026-12-17T12:43:32Z"
category: general
---
```

## Artifact: Parser unit test suite

**What it proves:** `ingest/parser.py` handles all 5 formats, rejects unsupported extensions, sanitizes path-traversal filenames, infers categories, and writes compliant YAML frontmatter.

**Why it matters:** Guarantees deterministic document IDs and safe filesystem writes across heterogeneous inputs.

**Command:**

```bash
.venv/bin/pytest tests/test_parser.py -v
```

**Result summary:** All 6 parser tests passed in 1.03s (and all 10 tests in the full suite passed in 1.04s).

```text
============================= test session starts ==============================
platform linux -- Python 3.12.3, pytest-9.2.0, pluggy-1.7.0 -- /home/nick/git/ogr/.venv/bin/python3
cachedir: .pytest_cache
rootdir: /home/nick/git/ogr
configfile: pyproject.toml
collecting ... 
collected 6 items                                                              

tests/test_parser.py::test_sha256_and_doc_id_are_deterministic PASSED    [ 16%]
tests/test_parser.py::test_sanitize_filename_prevents_traversal PASSED   [ 33%]
tests/test_parser.py::test_infer_category_from_inbox_subfolders PASSED   [ 50%]
tests/test_parser.py::test_parse_all_five_formats PASSED                 [ 66%]
tests/test_parser.py::test_parse_unsupported_extension_raises PASSED     [ 83%]
tests/test_parser.py::test_normalize_document_writes_frontmatter_and_stays_in_sources_dir PASSED [100%]

============================== 6 passed in 1.03s ===============================
```

## Reviewer Conclusion

Task 02 delivers a tested, path-safe multi-format parser producing provenance-tagged Markdown files ready for FTS5 indexing in Task 03.
