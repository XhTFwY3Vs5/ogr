---
name: review-ingest
description: Audit an ogr ingest for parse quality, FTS5/LightRAG store parity, and knowledge-graph extraction accuracy. Use when asked to review or audit an ingest, spot-check agent_ingest progress mid-run, or verify corpus quality before ogr sync.
---

# Review Ingest

Audit `data/` read-only across four layers: normalized Markdown sources, SQLite FTS5, LightRAG graph/vector stores, and sampled semantic extraction quality.

## Steps

1. **Run the deterministic audit:**
   ```bash
   .venv/bin/python -m ingest.audit --sample 12 --json
   ```
   Pass `--doc-id <doc_id>` when reviewing a single document. If the JSON payload is large, write it to a scratch file with `--output` and read it from there.

2. **Account for every deterministic finding:**
   - Inspect all `error` and `warning` entries in `findings`.
   - Check `status_parity` (FTS vs. cloud `kv_store_doc_status.json` vs. `agent_ingest/state.json`), `sources` parse flags, `fts` chunk stats, and `lightrag` metrics (`embedding_dims`, `dangling_source_ids_count`, `chunk_coverage_pct`, `orphan_nodes_count`, `duplicate_entity_candidates`).

3. **Grade every sampled chunk for semantic accuracy:**
   - When reviewing in the same conversation that ran `agent_ingest`, dispatch a fresh read-only `research` subagent with the `samples` array so extraction bias stays out of the review.
   - Grade **every** item in `samples` against this rubric:
     - **Parse quality:** Broken tables, dropped numbers/units, garbled characters, or flattened headings in `content`.
     - **Faithfulness:** Any entity description, number, unit, or relationship not directly supported by `content`.
     - **Recall:** Missed critical technical values (specs, measurements, dosages, ranges, part numbers, warnings, procedures), or `uncovered` chunks holding substantive domain content rather than TOC/boilerplate.
     - **Entity hygiene:** Fragmented duplicate entity names or incorrect `entity_type`s that split graph traversal.

4. **Spot-check source Markdown and FTS5 (when parse warnings exist or doing full-corpus sign-off):**
   - Inspect 2–3 dense technical sections in `data/sources/<doc_id>_*.md`.
   - Run 2–3 `.venv/bin/ogr search "<exact-term>"` queries (hyphenated codes, designations, exact numbers) to verify verbatim retrieval.

5. **Deliver the audit report:**
   - **Verdict:** `PASS`, `PASS WITH WARNINGS`, or `NEEDS FIXES`, plus exact ingest progress (`completed_batches/total_batches` or document counts).
   - **Deterministic summary:** Store counts and every `error` / `warning` finding.
   - **Semantic sample scorecard:** `N/N` chunks graded, issue counts per rubric axis, and exact `chunk_id` + entity/relationship citations for every defect.
   - **Next actions:** Specific batches, source files, or parser/extraction fixes needed, or confirmation to proceed / run `ogr sync`.
