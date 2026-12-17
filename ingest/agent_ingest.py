"""Agent-driven LightRAG ingestion bridge (`python -m ingest.agent_ingest`).

Allows any coding agent harness (Freebuff, Claude Code, Antigravity, etc.) to
extract entities and relationships interactively from staged chunk batches and
commit them directly into LightRAG via ``ainsert_custom_kg`` with zero LLM calls
and local Ollama ``nomic-embed-text`` embeddings.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
from dataclasses import dataclass
from datetime import datetime, timezone
import io
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import sys
from typing import Any

import httpx
from lightrag import LightRAG
import ollama

try:
    from lightrag.kg.shared_storage import initialize_pipeline_status
except ImportError:  # pragma: no cover - optional in older lightrag releases
    initialize_pipeline_status = None  # type: ignore[assignment]

try:
    from lightrag.utils import normalize_entity_name as _lightrag_normalize_entity_name
except ImportError:  # pragma: no cover - fallback if lightrag internal moves
    _lightrag_normalize_entity_name = None  # type: ignore[assignment]

from ingest.fts_index import chunk_markdown
from ingest.run_ingest import run_ingest
from ogr.config import Settings, load_settings
from ogr.embeddings import build_local_embedding_func

DEFAULT_BATCH_CHUNKS = 8
_STATE_VERSION = 1


@dataclass(frozen=True)
class NextBatchResult:
    """Outcome of preparing the next pending chunk batch for an agent."""

    status: str  # "pending" | "done"
    doc_id: str = ""
    source_file: str = ""
    category: str = ""
    batch_index: int = 0
    total_batches: int = 0
    remaining_docs: int = 0
    chunk_count: int = 0
    chunk_ids: tuple[str, ...] = ()
    pending_path: Path | None = None
    extracted_path: Path | None = None
    total_docs: int = 0


@dataclass(frozen=True)
class CommitResult:
    """Outcome of validating and committing an extracted KG batch."""

    ok: bool
    doc_id: str = ""
    batch_index: int = 0
    total_batches: int = 0
    chunks: int = 0
    entities: int = 0
    relationships: int = 0
    doc_complete: bool = False
    errors: tuple[str, ...] = ()


@dataclass(frozen=True)
class StatusSummary:
    """Summary of agent-driven and cloud LightRAG ingestion progress."""

    total_docs: int
    cloud_completed: int
    agent_completed: int
    in_progress: int
    pending_docs: int


def agent_ingest_dir(settings: Settings) -> Path:
    """Return the staging directory for agent-driven ingestion (outside lightrag_store/)."""
    return settings.data_dir / "agent_ingest"


def _state_path(settings: Settings) -> Path:
    return agent_ingest_dir(settings) / "state.json"


def _pending_dir(settings: Settings) -> Path:
    return agent_ingest_dir(settings) / "pending"


def _extracted_dir(settings: Settings) -> Path:
    return agent_ingest_dir(settings) / "extracted"


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _is_lightrag_store_initialized(store_dir: Path) -> bool:
    """Return True if store_dir exists and contains at least one non-hidden store file."""
    if not store_dir.is_dir():
        return False
    return any(
        item.is_file() and not item.name.startswith(".")
        for item in store_dir.iterdir()
    )


def _load_state(settings: Settings) -> dict[str, Any]:
    path = _state_path(settings)
    if not path.is_file():
        return {"version": _STATE_VERSION, "documents": {}}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"version": _STATE_VERSION, "documents": {}}
    if not isinstance(raw, dict):
        return {"version": _STATE_VERSION, "documents": {}}
    docs = raw.get("documents")
    if not isinstance(docs, dict):
        docs = {}
    return {"version": _STATE_VERSION, "documents": dict(docs)}


def _save_state_atomic(settings: Settings, state: dict[str, Any]) -> None:
    path = _state_path(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp_path.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp_path, path)


def _load_cloud_processed_doc_ids(settings: Settings) -> set[str]:
    status_path = settings.lightrag_store_dir / "kv_store_doc_status.json"
    if not status_path.is_file():
        return set()
    try:
        records = json.loads(status_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    if not isinstance(records, dict):
        return set()
    return {
        str(doc_id)
        for doc_id, record in records.items()
        if isinstance(record, dict) and record.get("status") == "processed"
    }


def _load_fts_documents(settings: Settings) -> list[dict[str, str]]:
    if not settings.fts_db_path.is_file():
        return []
    conn = sqlite3.connect(str(settings.fts_db_path))
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            """
            SELECT doc_id, source_file, category, normalized_path
            FROM documents
            ORDER BY source_file, doc_id
            """
        ).fetchall()
    except sqlite3.Error:
        return []
    finally:
        conn.close()

    return [
        {
            "doc_id": str(row["doc_id"]),
            "source_file": str(row["source_file"]),
            "category": str(row["category"]),
            "normalized_path": str(row["normalized_path"]),
        }
        for row in rows
    ]


def _cleanup_doc_staging_files(settings: Settings, doc_id: str) -> None:
    for folder in (_pending_dir(settings), _extracted_dir(settings)):
        if not folder.is_dir():
            continue
        for path in folder.glob(f"{doc_id}_b*.json"):
            try:
                path.unlink()
            except OSError:
                pass


def _reconcile_state(
    state: dict[str, Any],
    active_doc_ids: set[str],
    settings: Settings,
    *,
    clean_files: bool = True,
) -> dict[str, Any]:
    docs = dict(state.get("documents", {}))
    if not _is_lightrag_store_initialized(settings.lightrag_store_dir):
        if clean_files:
            for old_id in list(docs):
                _cleanup_doc_staging_files(settings, old_id)
        return {"version": _STATE_VERSION, "documents": {}}

    removed_ids = [doc_id for doc_id in docs if doc_id not in active_doc_ids]
    for old_id in removed_ids:
        docs.pop(old_id, None)
        if clean_files:
            _cleanup_doc_staging_files(settings, old_id)
    return {"version": _STATE_VERSION, "documents": docs}


def _sanitize_file_path(category: str, source_file: str) -> str:
    """Build a graph-safe relative file_path free of control/surrogate characters."""
    raw = f"{category}/{source_file}"
    cleaned_chars: list[str] = []
    for ch in raw:
        code = ord(ch)
        if code < 32 and ch != "\t":
            continue
        if 0xD800 <= code <= 0xDFFF or code in (0xFFFE, 0xFFFF):
            continue
        cleaned_chars.append(ch)
    cleaned = "".join(cleaned_chars).strip()
    return cleaned or "document.md"


def _build_doc_batches(doc_row: dict[str, str], batch_size: int) -> list[list[dict[str, Any]]]:
    norm_path = Path(doc_row["normalized_path"])
    markdown_text = norm_path.read_text(encoding="utf-8")
    chunks = chunk_markdown(markdown_text)
    if not chunks:
        return []

    source_file = doc_row["source_file"]
    category = doc_row["category"]
    formatted: list[dict[str, Any]] = []
    for idx, chunk in enumerate(chunks):
        header_part = f" | {chunk.section_header}" if chunk.section_header else ""
        prefixed = f"[{source_file}{header_part} | {category}]\n{chunk.content}"
        formatted.append(
            {
                "source_id": f"c{idx}",
                "chunk_order_index": idx,
                "section_header": chunk.section_header,
                "content": prefixed,
            }
        )

    return [
        formatted[start : start + batch_size]
        for start in range(0, len(formatted), batch_size)
    ]


def _normalize_entity_key(name: str) -> str:
    stripped = name.strip()
    if not stripped:
        return ""
    if callable(_lightrag_normalize_entity_name):
        try:
            return str(_lightrag_normalize_entity_name(stripped)).lower()
        except Exception:
            pass
    return re.sub(r"\s+", " ", stripped).lower()


def _merge_descriptions(existing: str, incoming: str) -> str:
    if not incoming:
        return existing
    if incoming in existing:
        return existing
    if existing in incoming:
        return incoming
    return f"{existing} {incoming}"


def _merge_keywords(existing: str, incoming: str) -> str:
    parts: list[str] = []
    seen: set[str] = set()
    for raw in (*existing.split(","), *incoming.split(",")):
        item = raw.strip()
        if not item:
            continue
        key = item.lower()
        if key not in seen:
            seen.add(key)
            parts.append(item)
    return ", ".join(parts)


def validate_and_build_custom_kg(
    extracted: Any,
    pending: dict[str, Any],
) -> tuple[dict[str, Any] | None, list[str]]:
    """Validate agent-extracted JSON against pending batch metadata and build LightRAG custom_kg."""
    errors: list[str] = []
    if not isinstance(extracted, dict):
        return None, ["Top-level JSON must be an object with doc_id, batch_index, entities, and relationships."]

    expected_doc_id = str(pending.get("doc_id", ""))
    expected_batch_index = int(pending.get("batch_index", 0))
    file_path = str(pending.get("file_path", "custom_kg"))
    pending_chunks = pending.get("chunks", [])
    valid_ids = {str(c["source_id"]) for c in pending_chunks}

    got_doc_id = extracted.get("doc_id")
    if not isinstance(got_doc_id, str) or got_doc_id.strip() != expected_doc_id:
        errors.append(f"doc_id must be {expected_doc_id!r}, got {got_doc_id!r}.")

    got_batch_index = extracted.get("batch_index")
    if (
        isinstance(got_batch_index, bool)
        or not isinstance(got_batch_index, int)
        or got_batch_index != expected_batch_index
    ):
        errors.append(
            f"batch_index must be {expected_batch_index}, got {got_batch_index!r}."
        )

    raw_entities = extracted.get("entities")
    if not isinstance(raw_entities, list):
        errors.append("entities must be a list.")
        raw_entities = []

    raw_relationships = extracted.get("relationships")
    if not isinstance(raw_relationships, list):
        errors.append("relationships must be a list.")
        raw_relationships = []

    valid_id_hint = ", ".join(sorted(valid_ids))

    for idx, ent in enumerate(raw_entities):
        if not isinstance(ent, dict):
            errors.append(f"entities[{idx}] must be an object.")
            continue
        ent_name = ent.get("entity_name")
        if not isinstance(ent_name, str) or not _normalize_entity_key(ent_name):
            errors.append(f"entities[{idx}].entity_name must be a non-empty string.")
        ent_type = ent.get("entity_type")
        if not isinstance(ent_type, str) or not ent_type.strip():
            errors.append(f"entities[{idx}].entity_type must be a non-empty string.")
        desc = ent.get("description")
        if not isinstance(desc, str) or not desc.strip():
            errors.append(f"entities[{idx}].description must be a non-empty string.")
        src_id = ent.get("source_id")
        if not isinstance(src_id, str) or src_id not in valid_ids:
            errors.append(
                f"entities[{idx}].source_id {src_id!r} is invalid; expected one of [{valid_id_hint}]."
            )

    for idx, rel in enumerate(raw_relationships):
        if not isinstance(rel, dict):
            errors.append(f"relationships[{idx}] must be an object.")
            continue
        src = rel.get("src_id")
        tgt = rel.get("tgt_id")
        src_key = _normalize_entity_key(src) if isinstance(src, str) else ""
        tgt_key = _normalize_entity_key(tgt) if isinstance(tgt, str) else ""
        if not isinstance(src, str) or not src_key:
            errors.append(f"relationships[{idx}].src_id must be a non-empty string.")
        if not isinstance(tgt, str) or not tgt_key:
            errors.append(f"relationships[{idx}].tgt_id must be a non-empty string.")
        if src_key and tgt_key and src_key == tgt_key:
            errors.append(
                f"relationships[{idx}] is a self-loop ({src!r} -> {tgt!r}); src_id and tgt_id must be different entities."
            )
        desc = rel.get("description")
        if not isinstance(desc, str) or not desc.strip():
            errors.append(f"relationships[{idx}].description must be a non-empty string.")
        kw = rel.get("keywords")
        if not isinstance(kw, str) or not kw.strip():
            errors.append(f"relationships[{idx}].keywords must be a non-empty string.")
        if "weight" in rel:
            weight = rel["weight"]
            if (
                isinstance(weight, bool)
                or not isinstance(weight, (int, float))
                or not math.isfinite(float(weight))
                or float(weight) < 1.0
            ):
                errors.append(
                    f"relationships[{idx}].weight must be a finite number >= 1.0, got {weight!r}."
                )
        src_chunk = rel.get("source_id")
        if not isinstance(src_chunk, str) or src_chunk not in valid_ids:
            errors.append(
                f"relationships[{idx}].source_id {src_chunk!r} is invalid; expected one of [{valid_id_hint}]."
            )

    if errors:
        return None, errors[:20]

    alias_map = {
        str(chunk["source_id"]): f"{expected_doc_id}#{chunk['source_id']}"
        for chunk in pending_chunks
    }

    kg_chunks = [
        {
            "content": str(chunk["content"]),
            "source_id": alias_map[str(chunk["source_id"])],
            "file_path": file_path,
            "chunk_order_index": int(chunk["chunk_order_index"]),
        }
        for chunk in pending_chunks
    ]

    merged_entities: dict[str, dict[str, Any]] = {}
    for ent in raw_entities:
        name = ent["entity_name"].strip()
        key = _normalize_entity_key(name)
        mapped_source = alias_map[ent["source_id"]]
        if key not in merged_entities:
            merged_entities[key] = {
                "entity_name": name,
                "entity_type": ent["entity_type"].strip(),
                "description": ent["description"].strip(),
                "source_id": mapped_source,
                "file_path": file_path,
            }
        else:
            existing = merged_entities[key]
            existing["description"] = _merge_descriptions(
                existing["description"], ent["description"].strip()
            )

    merged_rels: dict[tuple[str, str], dict[str, Any]] = {}
    for rel in raw_relationships:
        src = rel["src_id"].strip()
        tgt = rel["tgt_id"].strip()
        pair = tuple(sorted((_normalize_entity_key(src), _normalize_entity_key(tgt))))
        weight = float(rel.get("weight", 1.0))
        mapped_source = alias_map[rel["source_id"]]
        if pair not in merged_rels:
            merged_rels[pair] = {
                "src_id": src,
                "tgt_id": tgt,
                "description": rel["description"].strip(),
                "keywords": rel["keywords"].strip(),
                "weight": weight,
                "source_id": mapped_source,
                "file_path": file_path,
            }
        else:
            existing = merged_rels[pair]
            existing["description"] = _merge_descriptions(
                existing["description"], rel["description"].strip()
            )
            existing["keywords"] = _merge_keywords(
                existing["keywords"], rel["keywords"].strip()
            )
            existing["weight"] = max(float(existing["weight"]), weight)

    custom_kg = {
        "chunks": kg_chunks,
        "entities": list(merged_entities.values()),
        "relationships": list(merged_rels.values()),
    }
    return custom_kg, []


def prepare_next_batch(
    settings: Settings | None = None,
    *,
    batch_size: int = DEFAULT_BATCH_CHUNKS,
    skip_fts_scan: bool = False,
) -> NextBatchResult:
    """Scan inbox into FTS5 (unless skipped) and stage the next pending KG extraction batch."""
    if batch_size < 1:
        raise ValueError("batch_size must be >= 1")

    cfg = settings if settings is not None else load_settings()
    if not skip_fts_scan:
        with contextlib.redirect_stdout(io.StringIO()):
            run_ingest(cfg, include_rag=False)

    fts_docs = _load_fts_documents(cfg)
    active_doc_ids = {doc["doc_id"] for doc in fts_docs}
    state = _reconcile_state(_load_state(cfg), active_doc_ids, cfg, clean_files=True)
    cloud_processed = _load_cloud_processed_doc_ids(cfg)

    docs_state: dict[str, Any] = state["documents"]
    incomplete_docs = [
        doc
        for doc in fts_docs
        if doc["doc_id"] not in cloud_processed
        and docs_state.get(doc["doc_id"], {}).get("status") != "completed"
    ]

    for idx, doc_row in enumerate(incomplete_docs):
        doc_id = doc_row["doc_id"]
        batches = _build_doc_batches(doc_row, batch_size=batch_size)
        if not batches:
            docs_state[doc_id] = {
                "source_file": doc_row["source_file"],
                "category": doc_row["category"],
                "total_batches": 0,
                "completed_batches": [],
                "status": "completed",
                "updated_at": _utc_now_iso(),
            }
            _save_state_atomic(cfg, state)
            continue

        doc_entry = docs_state.get(doc_id, {})
        completed_set = {
            int(b)
            for b in doc_entry.get("completed_batches", [])
            if isinstance(b, int) and not isinstance(b, bool)
        }
        next_batch_idx = next(
            (b for b in range(len(batches)) if b not in completed_set),
            None,
        )
        if next_batch_idx is None:
            docs_state[doc_id] = {
                "source_file": doc_row["source_file"],
                "category": doc_row["category"],
                "total_batches": len(batches),
                "completed_batches": sorted(completed_set),
                "status": "completed",
                "updated_at": _utc_now_iso(),
            }
            _save_state_atomic(cfg, state)
            continue

        batch_chunks = batches[next_batch_idx]
        file_path = _sanitize_file_path(doc_row["category"], doc_row["source_file"])
        pending_path = _pending_dir(cfg) / f"{doc_id}_b{next_batch_idx}.json"
        extracted_path = _extracted_dir(cfg) / f"{doc_id}_b{next_batch_idx}.json"
        pending_path.parent.mkdir(parents=True, exist_ok=True)
        extracted_path.parent.mkdir(parents=True, exist_ok=True)

        pending_payload = {
            "doc_id": doc_id,
            "source_file": doc_row["source_file"],
            "category": doc_row["category"],
            "file_path": file_path,
            "batch_index": next_batch_idx,
            "total_batches": len(batches),
            "chunks": batch_chunks,
        }
        pending_path.write_text(
            json.dumps(pending_payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

        docs_state[doc_id] = {
            "source_file": doc_row["source_file"],
            "category": doc_row["category"],
            "total_batches": len(batches),
            "completed_batches": sorted(completed_set),
            "status": "in_progress",
            "updated_at": _utc_now_iso(),
        }
        _save_state_atomic(cfg, state)

        remaining_docs = len(incomplete_docs) - idx
        return NextBatchResult(
            status="pending",
            doc_id=doc_id,
            source_file=doc_row["source_file"],
            category=doc_row["category"],
            batch_index=next_batch_idx,
            total_batches=len(batches),
            remaining_docs=remaining_docs,
            chunk_count=len(batch_chunks),
            chunk_ids=tuple(str(c["source_id"]) for c in batch_chunks),
            pending_path=pending_path,
            extracted_path=extracted_path,
            total_docs=len(fts_docs),
        )

    _save_state_atomic(cfg, state)
    return NextBatchResult(status="done", total_docs=len(fts_docs))


def build_custom_kg_lightrag(settings: Settings) -> LightRAG:
    """Construct a LightRAG instance for zero-LLM custom KG commits using local Ollama embeddings."""
    settings.lightrag_store_dir.mkdir(parents=True, exist_ok=True)

    async def _forbid_llm(*args: Any, **kwargs: Any) -> str:
        raise RuntimeError("agent_ingest commit must not invoke an LLM.")

    return LightRAG(
        working_dir=str(settings.lightrag_store_dir),
        llm_model_func=_forbid_llm,
        llm_model_name="agent-custom-kg",
        embedding_func=build_local_embedding_func(settings),
        embedding_func_max_async=2,
    )


async def acommit_batch(
    extracted_path: Path,
    settings: Settings | None = None,
    *,
    pending_path: Path | None = None,
) -> CommitResult:
    """Validate an agent-extracted JSON file and insert it into LightRAG via ainsert_custom_kg."""
    cfg = settings if settings is not None else load_settings()

    if not extracted_path.is_file():
        return CommitResult(
            ok=False,
            errors=(f"Extracted JSON file not found: {extracted_path}",),
        )

    try:
        extracted = json.loads(extracted_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return CommitResult(
            ok=False,
            errors=(f"Invalid JSON in {extracted_path}: {exc}",),
        )

    if not isinstance(extracted, dict):
        return CommitResult(
            ok=False,
            errors=("Top-level JSON must be an object with doc_id, batch_index, entities, and relationships.",),
        )

    doc_id = extracted.get("doc_id")
    batch_index = extracted.get("batch_index")
    if pending_path is None:
        if (
            not isinstance(doc_id, str)
            or not doc_id.strip()
            or isinstance(batch_index, bool)
            or not isinstance(batch_index, int)
        ):
            return CommitResult(
                ok=False,
                errors=("Extracted JSON must include string 'doc_id' and integer 'batch_index' to locate its pending batch.",),
            )
        resolved_pending = _pending_dir(cfg) / f"{doc_id.strip()}_b{batch_index}.json"
    else:
        resolved_pending = pending_path

    if not resolved_pending.is_file():
        return CommitResult(
            ok=False,
            errors=(
                f"Pending batch file not found: {resolved_pending}. "
                "Run `python -m ingest.agent_ingest next` first."
            ),
        )

    try:
        pending = json.loads(resolved_pending.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return CommitResult(
            ok=False,
            errors=(f"Could not read pending batch {resolved_pending}: {exc}",),
        )

    custom_kg, errors = validate_and_build_custom_kg(extracted, pending)
    if custom_kg is None or errors:
        return CommitResult(
            ok=False,
            doc_id=str(pending.get("doc_id", "")),
            batch_index=int(pending.get("batch_index", 0)),
            total_batches=int(pending.get("total_batches", 0)),
            errors=tuple(errors),
        )

    resolved_doc_id = str(pending["doc_id"])
    resolved_batch_index = int(pending["batch_index"])
    total_batches = int(pending["total_batches"])

    rag = build_custom_kg_lightrag(cfg)
    await rag.initialize_storages()
    if callable(initialize_pipeline_status):
        await initialize_pipeline_status()
    try:
        await rag.ainsert_custom_kg(custom_kg, full_doc_id=resolved_doc_id)
    except (
        httpx.HTTPError,
        ollama.ResponseError,
        ConnectionError,
        TimeoutError,
        OSError,
    ) as exc:
        return CommitResult(
            ok=False,
            doc_id=resolved_doc_id,
            batch_index=resolved_batch_index,
            total_batches=total_batches,
            errors=(
                f"Local Ollama embedding request failed at {cfg.ollama_host} "
                f"(model={cfg.embed_model}): {exc}. "
                f"Ensure Ollama is running (`ollama serve`) and `{cfg.embed_model}` is pulled.",
            ),
        )
    except Exception as exc:
        return CommitResult(
            ok=False,
            doc_id=resolved_doc_id,
            batch_index=resolved_batch_index,
            total_batches=total_batches,
            errors=(f"LightRAG custom KG insert failed: {exc}",),
        )
    finally:
        await rag.finalize_storages()

    state = _load_state(cfg)
    docs_state = state["documents"]
    existing = docs_state.get(resolved_doc_id, {})
    completed = sorted(
        {
            *[
                int(b)
                for b in existing.get("completed_batches", [])
                if isinstance(b, int) and not isinstance(b, bool)
            ],
            resolved_batch_index,
        }
    )
    doc_complete = len(completed) >= total_batches
    docs_state[resolved_doc_id] = {
        "source_file": str(pending.get("source_file", existing.get("source_file", ""))),
        "category": str(pending.get("category", existing.get("category", ""))),
        "total_batches": total_batches,
        "completed_batches": completed,
        "status": "completed" if doc_complete else "in_progress",
        "updated_at": _utc_now_iso(),
    }
    _save_state_atomic(cfg, state)

    for staging_file in (resolved_pending, extracted_path):
        try:
            staging_file.unlink()
        except OSError:
            pass

    return CommitResult(
        ok=True,
        doc_id=resolved_doc_id,
        batch_index=resolved_batch_index,
        total_batches=total_batches,
        chunks=len(custom_kg["chunks"]),
        entities=len(custom_kg["entities"]),
        relationships=len(custom_kg["relationships"]),
        doc_complete=doc_complete,
    )


def get_ingest_status(settings: Settings | None = None) -> StatusSummary:
    """Return a read-only summary of agent and cloud LightRAG ingestion progress."""
    cfg = settings if settings is not None else load_settings()
    fts_docs = _load_fts_documents(cfg)
    active_doc_ids = {doc["doc_id"] for doc in fts_docs}
    state = _reconcile_state(_load_state(cfg), active_doc_ids, cfg, clean_files=False)
    cloud_processed = _load_cloud_processed_doc_ids(cfg)

    docs_state = state["documents"]
    cloud_count = 0
    agent_count = 0
    in_progress_count = 0
    pending_count = 0

    for doc in fts_docs:
        doc_id = doc["doc_id"]
        if doc_id in cloud_processed:
            cloud_count += 1
        else:
            doc_status = docs_state.get(doc_id, {}).get("status")
            if doc_status == "completed":
                agent_count += 1
            elif doc_status == "in_progress":
                in_progress_count += 1
            else:
                pending_count += 1

    return StatusSummary(
        total_docs=len(fts_docs),
        cloud_completed=cloud_count,
        agent_completed=agent_count,
        in_progress=in_progress_count,
        pending_docs=pending_count,
    )


def _print_next_result(result: NextBatchResult) -> None:
    if result.status == "done":
        print("STATUS: DONE")
        print(f"All {result.total_docs} indexed document(s) are ingested into LightRAG.")
        return

    ids_csv = ", ".join(result.chunk_ids)
    print("STATUS: PENDING")
    print(
        f"DOC: {result.doc_id} ({result.source_file}, category={result.category}) "
        f"| BATCH: {result.batch_index + 1}/{result.total_batches} "
        f"| REMAINING_DOCS: {result.remaining_docs}"
    )
    print(f"INPUT_FILE: {result.pending_path}")
    print(f"OUTPUT_FILE: {result.extracted_path}")
    print(f"VALID_SOURCE_IDS: {ids_csv}")
    print(f"NEXT_COMMAND: .venv/bin/python -m ingest.agent_ingest commit {result.extracted_path}")
    print(
        "SCHEMA: "
        f'{{"doc_id": "{result.doc_id}", "batch_index": {result.batch_index}, '
        '"entities": [{"entity_name": "...", "entity_type": "...", "description": "...", "source_id": "c0"}], '
        '"relationships": [{"src_id": "...", "tgt_id": "...", "description": "...", "keywords": "k1, k2", "weight": 1.0, "source_id": "c0"}]}}'
    )


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m ingest.agent_ingest",
        description="Agent-driven LightRAG ingestion bridge (zero cloud API key required).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    next_p = sub.add_parser(
        "next",
        help="Scan inbox into FTS5 and stage the next pending chunk batch.",
    )
    next_p.add_argument(
        "--batch-size",
        type=int,
        default=DEFAULT_BATCH_CHUNKS,
        help=f"Maximum chunks per extraction batch (default: {DEFAULT_BATCH_CHUNKS}).",
    )
    next_p.add_argument(
        "--skip-fts-scan",
        action="store_true",
        help="Skip scanning inbox/ into FTS5 before selecting the next batch.",
    )

    commit_p = sub.add_parser(
        "commit",
        help="Validate an extracted JSON batch and write it to LightRAG.",
    )
    commit_p.add_argument(
        "extracted_json",
        type=Path,
        help="Path to the agent-written extracted KG JSON file.",
    )
    commit_p.add_argument(
        "--pending",
        type=Path,
        default=None,
        help="Optional explicit path to the corresponding pending batch JSON file.",
    )

    sub.add_parser(
        "status",
        help="Show document ingestion progress across FTS5, cloud LightRAG, and agent ingest.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for `python -m ingest.agent_ingest`."""
    args = _build_arg_parser().parse_args(argv)
    cfg = load_settings()

    if args.command == "next":
        try:
            result = prepare_next_batch(
                cfg,
                batch_size=args.batch_size,
                skip_fts_scan=args.skip_fts_scan,
            )
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        _print_next_result(result)
        return 0

    if args.command == "commit":
        commit_res = asyncio.run(
            acommit_batch(
                args.extracted_json,
                settings=cfg,
                pending_path=args.pending,
            )
        )
        if not commit_res.ok:
            for err in commit_res.errors:
                print(f"Error: {err}", file=sys.stderr)
            return 1
        print(
            "COMMITTED: "
            f"doc_id={commit_res.doc_id} "
            f"batch={commit_res.batch_index + 1}/{commit_res.total_batches} "
            f"chunks={commit_res.chunks} "
            f"entities={commit_res.entities} "
            f"relationships={commit_res.relationships} "
            f"doc_complete={commit_res.doc_complete}"
        )
        return 0

    if args.command == "status":
        summary = get_ingest_status(cfg)
        print(
            f"Agent ingest status: total_docs={summary.total_docs} "
            f"cloud_completed={summary.cloud_completed} "
            f"agent_completed={summary.agent_completed} "
            f"in_progress={summary.in_progress} "
            f"pending={summary.pending_docs}"
        )
        return 0

    return 1  # pragma: no cover


if __name__ == "__main__":
    raise SystemExit(main())
