"""Read-only, 100% offline ingest quality and parity auditor (`python -m ingest.audit`)."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
import difflib
import json
from pathlib import Path
import random
import re
import sqlite3
import sys
from typing import Any, Literal
import xml.etree.ElementTree as ET

from ogr.config import Settings, load_settings

EXPECTED_EMBEDDING_DIM = 768

_FRONTMATTER_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|\Z)", re.DOTALL)
_HEADER_RE = re.compile(r"^(#{1,3})\s+(.+?)\s*$")
_REQUIRED_FRONTMATTER_KEYS: tuple[str, ...] = (
    "source_file",
    "doc_id",
    "ingested_at",
    "category",
)
_TECH_UNIT_RE = re.compile(
    r"\b\d+(?:\.\d+)?\s*(?:%|mm|cm|m|km|ft|in|lb|lbs|oz|kg|mg|ml|l|v|a|w|awg|hz|mhz|deg|°|psi|rpm|mph|kts|sec|min|hr|hrs|days?)\b",
    re.IGNORECASE,
)
_R_VALUE_RE = re.compile(r"\bR-\d+\b", re.IGNORECASE)
_NUMBERED_STEP_RE = re.compile(r"^\s*\d+\.\s+", re.MULTILINE)
_CAUTION_RE = re.compile(r"\b(?:WARNING|CAUTION|NOTE)\b")
_LEADING_ARTICLE_RE = re.compile(r"^(?:the|a|an)\s+", re.IGNORECASE)
_NON_ALNUM_RE = re.compile(r"[^a-z0-9\s]+")
_MULTI_SPACE_RE = re.compile(r"\s+")


@dataclass(frozen=True)
class Finding:
    """A single structured audit finding."""

    severity: Literal["error", "warning", "info"]
    category: str
    message: str
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class AuditReport:
    """Complete read-only audit report for an `ogr` data directory."""

    status: Literal["ok", "warn", "fail"]
    data_dir: str
    doc_id_filter: str | None
    sources: dict[str, Any]
    fts: dict[str, Any]
    status_parity: list[dict[str, Any]]
    lightrag: dict[str, Any]
    samples: list[dict[str, Any]]
    findings: list[Finding]

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "data_dir": self.data_dir,
            "doc_id_filter": self.doc_id_filter,
            "sources": self.sources,
            "fts": self.fts,
            "status_parity": self.status_parity,
            "lightrag": self.lightrag,
            "samples": self.samples,
            "findings": [f.to_dict() for f in self.findings],
        }


def _strip_ns(tag: str) -> str:
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def _read_json_safe(
    path: Path,
    *,
    category: str,
    findings: list[Finding],
) -> tuple[Any | None, bool]:
    """Read JSON without mutating state; return (data, exists_and_valid)."""
    if not path.is_file():
        return None, False
    try:
        raw = path.read_text(encoding="utf-8")
        return json.loads(raw), True
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        findings.append(
            Finding(
                severity="error",
                category=category,
                message=f"Failed to parse JSON file {path.name}: {exc}",
                details={"path": str(path), "error": str(exc)},
            )
        )
        return None, False


def _parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    match = _FRONTMATTER_RE.match(text)
    if not match:
        return {}, text
    meta: dict[str, str] = {}
    for line in match.group(1).splitlines():
        if ":" not in line:
            continue
        key, val = line.split(":", 1)
        k = key.strip()
        v = val.strip().strip('"').strip("'")
        if k:
            meta[k] = v
    body = text[match.end() :]
    return meta, body


def _count_ragged_table_blocks(lines: list[str]) -> int:
    """Count Markdown table blocks whose rows have inconsistent column counts."""
    blocks: list[list[str]] = []
    current: list[str] = []
    in_fence = False

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            if current:
                blocks.append(current)
                current = []
            continue
        if in_fence:
            continue

        if stripped.startswith("|") and "|" in stripped[1:]:
            current.append(stripped)
        else:
            if current:
                blocks.append(current)
                current = []
    if current:
        blocks.append(current)

    ragged = 0
    for block in blocks:
        if len(block) < 2:
            continue
        has_separator = any(
            re.match(r"^\|[\s:\-\|]+\|$", row) and "-" in row for row in block
        )
        if not has_separator and len(block) < 3:
            continue
        col_counts = []
        for row in block:
            trimmed = row.strip("|")
            col_counts.append(len(trimmed.split("|")))
        if len(set(col_counts)) > 1:
            ragged += 1
    return ragged


def _inspect_markdown_source(
    path: Path,
    *,
    expected_doc_id: str | None = None,
    expected_source_file: str | None = None,
    expected_category: str | None = None,
) -> tuple[dict[str, Any], list[Finding]]:
    findings: list[Finding] = []
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        findings.append(
            Finding(
                severity="error",
                category="sources",
                message=f"Could not read source markdown {path.name}: {exc}",
                details={"path": str(path)},
            )
        )
        return {
            "doc_id": expected_doc_id or "",
            "source_file": expected_source_file or "",
            "category": expected_category or "",
            "path": str(path),
            "frontmatter_ok": False,
            "missing_frontmatter_keys": list(_REQUIRED_FRONTMATTER_KEYS),
            "h1_count": 0,
            "h2_count": 0,
            "h3_count": 0,
            "body_chars": 0,
            "replacement_chars": 0,
            "long_lines_count": 0,
            "ragged_table_blocks": 0,
        }, findings

    meta, body = _parse_frontmatter(text)
    missing_keys = [k for k in _REQUIRED_FRONTMATTER_KEYS if not meta.get(k)]
    frontmatter_ok = len(missing_keys) == 0

    if not frontmatter_ok:
        findings.append(
            Finding(
                severity="warning",
                category="sources",
                message=f"Source {path.name} is missing frontmatter keys: {', '.join(missing_keys)}",
                details={"path": str(path), "missing_keys": missing_keys},
            )
        )

    doc_id = expected_doc_id or meta.get("doc_id", "")
    source_file = expected_source_file or meta.get("source_file", "")
    category = expected_category or meta.get("category", "")

    h1_count = 0
    h2_count = 0
    h3_count = 0
    in_fence = False
    body_lines = body.splitlines()
    for line in body_lines:
        stripped = line.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        match = _HEADER_RE.match(line)
        if match:
            level = len(match.group(1))
            if level == 1:
                h1_count += 1
            elif level == 2:
                h2_count += 1
            elif level == 3:
                h3_count += 1

    replacement_chars = body.count("\ufffd") + body.count("\x00")
    long_lines_count = sum(1 for line in body_lines if len(line) > 2000)
    ragged_table_blocks = _count_ragged_table_blocks(body_lines)
    body_chars = len(body.strip())

    if replacement_chars > 0:
        findings.append(
            Finding(
                severity="warning",
                category="sources",
                message=f"Source {path.name} contains {replacement_chars} replacement/null character(s).",
                details={"doc_id": doc_id, "replacement_chars": replacement_chars},
            )
        )
    if long_lines_count > 0:
        findings.append(
            Finding(
                severity="warning",
                category="sources",
                message=f"Source {path.name} has {long_lines_count} line(s) longer than 2000 characters.",
                details={"doc_id": doc_id, "long_lines_count": long_lines_count},
            )
        )
    if ragged_table_blocks > 0:
        findings.append(
            Finding(
                severity="warning",
                category="sources",
                message=f"Source {path.name} has {ragged_table_blocks} ragged Markdown table block(s).",
                details={"doc_id": doc_id, "ragged_table_blocks": ragged_table_blocks},
            )
        )
    if body_chars < 100:
        findings.append(
            Finding(
                severity="warning",
                category="sources",
                message=f"Source {path.name} has unusually short body ({body_chars} chars).",
                details={"doc_id": doc_id, "body_chars": body_chars},
            )
        )

    info = {
        "doc_id": doc_id,
        "source_file": source_file,
        "category": category,
        "path": str(path),
        "frontmatter_ok": frontmatter_ok,
        "missing_frontmatter_keys": missing_keys,
        "h1_count": h1_count,
        "h2_count": h2_count,
        "h3_count": h3_count,
        "body_chars": body_chars,
        "replacement_chars": replacement_chars,
        "long_lines_count": long_lines_count,
        "ragged_table_blocks": ragged_table_blocks,
    }
    return info, findings


def _inspect_fts(
    settings: Settings,
    doc_id_filter: str | None,
) -> tuple[dict[str, Any], dict[str, dict[str, Any]], list[Finding]]:
    """Inspect data/fts.db in read-only URI mode."""
    findings: list[Finding] = []
    fts_docs: dict[str, dict[str, Any]] = {}
    db_path = settings.fts_db_path

    if not db_path.is_file():
        findings.append(
            Finding(
                severity="warning",
                category="fts",
                message=f"FTS5 database not found at {db_path}.",
                details={"path": str(db_path)},
            )
        )
        return {
            "db_exists": False,
            "doc_count": 0,
            "chunk_count": 0,
            "empty_docs": [],
            "orphan_chunk_doc_ids": [],
            "blank_header_chunks": 0,
            "blank_header_pct": 0.0,
            "tiny_chunks_lt_50": 0,
            "oversized_chunks_gt_2500": 0,
            "length_min": 0,
            "length_p50": 0,
            "length_max": 0,
        }, fts_docs, findings

    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row

        if doc_id_filter:
            doc_rows = conn.execute(
                "SELECT doc_id, sha256, source_file, category, ingested_at, normalized_path "
                "FROM documents WHERE doc_id = ? ORDER BY doc_id",
                (doc_id_filter,),
            ).fetchall()
            chunk_rows = conn.execute(
                "SELECT doc_id, section_header, length(content) AS content_len "
                "FROM chunks_fts WHERE doc_id = ?",
                (doc_id_filter,),
            ).fetchall()
        else:
            doc_rows = conn.execute(
                "SELECT doc_id, sha256, source_file, category, ingested_at, normalized_path "
                "FROM documents ORDER BY doc_id"
            ).fetchall()
            chunk_rows = conn.execute(
                "SELECT doc_id, section_header, length(content) AS content_len FROM chunks_fts"
            ).fetchall()
    except sqlite3.Error as exc:
        findings.append(
            Finding(
                severity="error",
                category="fts",
                message=f"Failed to read FTS5 database {db_path}: {exc}",
                details={"path": str(db_path), "error": str(exc)},
            )
        )
        return {
            "db_exists": True,
            "doc_count": 0,
            "chunk_count": 0,
            "empty_docs": [],
            "orphan_chunk_doc_ids": [],
            "blank_header_chunks": 0,
            "blank_header_pct": 0.0,
            "tiny_chunks_lt_50": 0,
            "oversized_chunks_gt_2500": 0,
            "length_min": 0,
            "length_p50": 0,
            "length_max": 0,
        }, fts_docs, findings
    finally:
        if conn is not None:
            conn.close()

    for row in doc_rows:
        did = str(row["doc_id"])
        fts_docs[did] = {
            "doc_id": did,
            "sha256": str(row["sha256"] or ""),
            "source_file": str(row["source_file"] or ""),
            "category": str(row["category"] or ""),
            "ingested_at": str(row["ingested_at"] or ""),
            "normalized_path": str(row["normalized_path"] or ""),
            "chunk_count": 0,
        }

    chunk_counts_by_doc: Counter[str] = Counter()
    blank_headers = 0
    tiny_chunks = 0
    oversized_chunks = 0
    lengths: list[int] = []

    for row in chunk_rows:
        did = str(row["doc_id"])
        chunk_counts_by_doc[did] += 1
        header = str(row["section_header"] or "").strip()
        if not header:
            blank_headers += 1
        clen = int(row["content_len"] or 0)
        lengths.append(clen)
        if clen < 50:
            tiny_chunks += 1
        if clen > 2500:
            oversized_chunks += 1

    for did, count in chunk_counts_by_doc.items():
        if did in fts_docs:
            fts_docs[did]["chunk_count"] = count

    empty_docs = sorted(did for did, info in fts_docs.items() if info["chunk_count"] == 0)
    orphan_chunk_doc_ids = sorted(
        did for did in chunk_counts_by_doc if did not in fts_docs
    )

    if empty_docs:
        findings.append(
            Finding(
                severity="error",
                category="fts",
                message=f"{len(empty_docs)} document(s) in `documents` have 0 FTS5 chunks.",
                details={"empty_docs": empty_docs},
            )
        )
    if orphan_chunk_doc_ids:
        findings.append(
            Finding(
                severity="error",
                category="fts",
                message=f"{len(orphan_chunk_doc_ids)} doc_id(s) in `chunks_fts` have no row in `documents`.",
                details={"orphan_chunk_doc_ids": orphan_chunk_doc_ids},
            )
        )

    chunk_count = len(chunk_rows)
    blank_header_pct = round((blank_headers / chunk_count) * 100.0, 2) if chunk_count else 0.0

    if chunk_count >= 10 and blank_header_pct > 25.0:
        findings.append(
            Finding(
                severity="warning",
                category="fts",
                message=(
                    f"{blank_headers}/{chunk_count} FTS5 chunks ({blank_header_pct}%) "
                    "have blank section headers."
                ),
                details={"blank_header_chunks": blank_headers, "blank_header_pct": blank_header_pct},
            )
        )
    if tiny_chunks > 0:
        findings.append(
            Finding(
                severity="info",
                category="fts",
                message=f"{tiny_chunks} FTS5 chunk(s) are shorter than 50 characters.",
                details={"tiny_chunks_lt_50": tiny_chunks},
            )
        )
    if oversized_chunks > 0:
        findings.append(
            Finding(
                severity="warning",
                category="fts",
                message=f"{oversized_chunks} FTS5 chunk(s) exceed 2500 characters.",
                details={"oversized_chunks_gt_2500": oversized_chunks},
            )
        )

    lengths.sort()
    length_min = lengths[0] if lengths else 0
    length_p50 = lengths[len(lengths) // 2] if lengths else 0
    length_max = lengths[-1] if lengths else 0

    summary = {
        "db_exists": True,
        "doc_count": len(fts_docs),
        "chunk_count": chunk_count,
        "empty_docs": empty_docs,
        "orphan_chunk_doc_ids": orphan_chunk_doc_ids,
        "blank_header_chunks": blank_headers,
        "blank_header_pct": blank_header_pct,
        "tiny_chunks_lt_50": tiny_chunks,
        "oversized_chunks_gt_2500": oversized_chunks,
        "length_min": length_min,
        "length_p50": length_p50,
        "length_max": length_max,
    }
    return summary, fts_docs, findings


def _inspect_sources(
    settings: Settings,
    fts_docs: dict[str, dict[str, Any]],
    doc_id_filter: str | None,
) -> tuple[dict[str, Any], list[Finding]]:
    findings: list[Finding] = []
    sources_dir = settings.sources_dir
    on_disk_paths: list[Path] = []
    if sources_dir.is_dir():
        on_disk_paths = sorted(p for p in sources_dir.glob("*.md") if p.is_file())

    if doc_id_filter:
        on_disk_paths = [
            p for p in on_disk_paths if p.name.startswith(f"{doc_id_filter}_")
        ]

    registered_paths: dict[Path, dict[str, Any]] = {}
    missing_source_files: list[str] = []
    per_doc: list[dict[str, Any]] = []
    inspected_paths: set[Path] = set()

    for did, doc_info in sorted(fts_docs.items()):
        norm_raw = doc_info.get("normalized_path", "")
        candidate = Path(norm_raw) if norm_raw else None
        if candidate is None or not candidate.is_file():
            # Fallback to <sources_dir>/<doc_id>_*.md if path moved across machines
            matches = (
                sorted(sources_dir.glob(f"{did}_*.md"))
                if sources_dir.is_dir()
                else []
            )
            candidate = matches[0] if matches else candidate

        if candidate is None or not candidate.is_file():
            missing_source_files.append(did)
            findings.append(
                Finding(
                    severity="error",
                    category="sources",
                    message=f"Normalized markdown missing for doc_id={did}.",
                    details={"doc_id": did, "expected_path": norm_raw},
                )
            )
            continue

        resolved = candidate.resolve()
        registered_paths[resolved] = doc_info
        inspected_paths.add(resolved)
        doc_summary, doc_findings = _inspect_markdown_source(
            candidate,
            expected_doc_id=did,
            expected_source_file=doc_info.get("source_file"),
            expected_category=doc_info.get("category"),
        )
        per_doc.append(doc_summary)
        findings.extend(doc_findings)

    orphan_source_files: list[str] = []
    for disk_path in on_disk_paths:
        if disk_path.resolve() not in inspected_paths:
            orphan_source_files.append(disk_path.name)
            doc_summary, doc_findings = _inspect_markdown_source(disk_path)
            per_doc.append(doc_summary)
            findings.extend(doc_findings)

    if orphan_source_files:
        findings.append(
            Finding(
                severity="warning",
                category="sources",
                message=(
                    f"{len(orphan_source_files)} markdown file(s) in {sources_dir} "
                    "are not registered in FTS5 `documents`."
                ),
                details={"orphan_source_files": orphan_source_files},
            )
        )

    summary = {
        "registered_docs": len(fts_docs),
        "source_files_on_disk": len(on_disk_paths),
        "missing_source_files": missing_source_files,
        "orphan_source_files": orphan_source_files,
        "per_doc": per_doc,
    }
    return summary, findings


def _inspect_status_parity(
    settings: Settings,
    fts_docs: dict[str, dict[str, Any]],
    doc_id_filter: str | None,
) -> tuple[list[dict[str, Any]], list[Finding]]:
    findings: list[Finding] = []
    doc_status_path = settings.lightrag_store_dir / "kv_store_doc_status.json"
    agent_state_path = settings.data_dir / "agent_ingest" / "state.json"

    cloud_raw, _ = _read_json_safe(
        doc_status_path, category="parity", findings=findings
    )
    agent_raw, _ = _read_json_safe(
        agent_state_path, category="parity", findings=findings
    )

    cloud_docs: dict[str, Any] = cloud_raw if isinstance(cloud_raw, dict) else {}
    agent_docs: dict[str, Any] = (
        agent_raw.get("documents", {})
        if isinstance(agent_raw, dict) and isinstance(agent_raw.get("documents"), dict)
        else {}
    )

    all_doc_ids = sorted(set(fts_docs) | set(cloud_docs) | set(agent_docs))
    if doc_id_filter:
        all_doc_ids = [did for did in all_doc_ids if did == doc_id_filter]

    parity_rows: list[dict[str, Any]] = []
    for did in all_doc_ids:
        fts_entry = fts_docs.get(did)
        cloud_entry = cloud_docs.get(did) if isinstance(cloud_docs.get(did), dict) else None
        agent_entry = agent_docs.get(did) if isinstance(agent_docs.get(did), dict) else None

        cloud_status = str(cloud_entry.get("status", "")) if cloud_entry else None
        agent_status = str(agent_entry.get("status", "")) if agent_entry else None
        completed_batches_raw = (
            agent_entry.get("completed_batches", []) if agent_entry else []
        )
        completed_batches = (
            len(completed_batches_raw) if isinstance(completed_batches_raw, list) else 0
        )
        total_batches = (
            int(agent_entry.get("total_batches", 0))
            if agent_entry and isinstance(agent_entry.get("total_batches"), int)
            else 0
        )

        source_file = (
            (fts_entry or {}).get("source_file")
            or (agent_entry or {}).get("source_file")
            or ""
        )
        category = (
            (fts_entry or {}).get("category")
            or (agent_entry or {}).get("category")
            or ""
        )

        parity_rows.append(
            {
                "doc_id": did,
                "source_file": source_file,
                "category": category,
                "in_fts": fts_entry is not None,
                "fts_chunks": int((fts_entry or {}).get("chunk_count", 0)),
                "cloud_status": cloud_status,
                "agent_status": agent_status,
                "agent_completed_batches": completed_batches,
                "agent_total_batches": total_batches,
            }
        )

        if cloud_status in {"processing", "failed"}:
            extra = (
                " (agent_ingest is active for this doc; leftover unembedded cloud chunks may exist)"
                if agent_entry is not None
                else ""
            )
            findings.append(
                Finding(
                    severity="warning",
                    category="parity",
                    message=f"Cloud LightRAG doc_status for {did} is {cloud_status!r}{extra}.",
                    details={
                        "doc_id": did,
                        "cloud_status": cloud_status,
                        "agent_status": agent_status,
                    },
                )
            )
        if agent_status == "in_progress":
            findings.append(
                Finding(
                    severity="info",
                    category="parity",
                    message=(
                        f"agent_ingest for {did} is in_progress "
                        f"({completed_batches}/{total_batches} batches committed)."
                    ),
                    details={
                        "doc_id": did,
                        "completed_batches": completed_batches,
                        "total_batches": total_batches,
                    },
                )
            )
        if (
            fts_entry is not None
            and cloud_status != "processed"
            and completed_batches == 0
            and agent_status != "completed"
        ):
            findings.append(
                Finding(
                    severity="warning",
                    category="parity",
                    message=f"Document {did} is in FTS5 but has no completed LightRAG or agent_ingest progress.",
                    details={"doc_id": did},
                )
            )

    return parity_rows, findings


def _parse_graphml(
    graphml_path: Path,
    findings: list[Finding],
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]], bool]:
    if not graphml_path.is_file():
        return {}, [], False

    try:
        tree = ET.parse(graphml_path)
    except (ET.ParseError, OSError) as exc:
        findings.append(
            Finding(
                severity="error",
                category="lightrag",
                message=f"Failed to parse GraphML {graphml_path.name}: {exc}",
                details={"path": str(graphml_path), "error": str(exc)},
            )
        )
        return {}, [], False

    root = tree.getroot()
    key_map: dict[str, tuple[str, str]] = {}
    graph_elem: ET.Element | None = None

    for child in root:
        tag = _strip_ns(child.tag)
        if tag == "key":
            kid = child.attrib.get("id", "")
            kfor = child.attrib.get("for", "")
            kname = child.attrib.get("attr.name", "") or kid
            if kid:
                key_map[kid] = (kfor, kname)
        elif tag == "graph":
            graph_elem = child

    if graph_elem is None:
        return {}, [], True

    nodes: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []

    for elem in graph_elem:
        tag = _strip_ns(elem.tag)
        if tag == "node":
            node_id = elem.attrib.get("id", "")
            attrs: dict[str, Any] = {"id": node_id}
            for data_el in elem:
                if _strip_ns(data_el.tag) != "data":
                    continue
                k = data_el.attrib.get("key", "")
                _, attr_name = key_map.get(k, ("node", k))
                attrs[attr_name] = data_el.text or ""
            entity_name = str(attrs.get("entity_id") or node_id)
            attrs["entity_name"] = entity_name
            nodes[node_id] = attrs
        elif tag == "edge":
            src = elem.attrib.get("source", "")
            tgt = elem.attrib.get("target", "")
            attrs = {"src_id": src, "tgt_id": tgt}
            for data_el in elem:
                if _strip_ns(data_el.tag) != "data":
                    continue
                k = data_el.attrib.get("key", "")
                _, attr_name = key_map.get(k, ("edge", k))
                attrs[attr_name] = data_el.text or ""
            edges.append(attrs)

    return nodes, edges, True


def _split_source_ids(raw: Any) -> list[str]:
    if not isinstance(raw, str) or not raw.strip():
        return []
    return [part.strip() for part in raw.split("<SEP>") if part.strip()]


def _normalize_entity_canonical(name: str) -> str:
    text = name.strip().lower()
    text = _LEADING_ARTICLE_RE.sub("", text)
    if text.endswith("'s") or text.endswith("’s"):
        text = text[:-2]
    text = _NON_ALNUM_RE.sub(" ", text)
    text = _MULTI_SPACE_RE.sub(" ", text).strip()
    return text


def _find_duplicate_entities(entity_names: list[str], *, limit: int = 20) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    seen_groups: set[tuple[str, ...]] = set()

    # 1. Exact canonical matches (case, articles, punctuation, possessive)
    by_canonical: dict[str, list[str]] = defaultdict(list)
    for name in sorted(set(entity_names)):
        canon = _normalize_entity_canonical(name)
        if canon:
            by_canonical[canon].append(name)

    for canon, names in sorted(by_canonical.items()):
        if len(names) > 1:
            key = tuple(sorted(names))
            if key not in seen_groups:
                seen_groups.add(key)
                candidates.append({"reason": "normalized_match", "entities": list(key)})
                if len(candidates) >= limit:
                    return candidates

    # 2. Singular/plural trailing 's' on canonical form (len >= 4)
    canon_keys = sorted(by_canonical.keys())
    canon_set = set(canon_keys)
    for canon in canon_keys:
        if len(canon) >= 4 and not canon.endswith("s") and f"{canon}s" in canon_set:
            combined = sorted(set(by_canonical[canon] + by_canonical[f"{canon}s"]))
            key = tuple(combined)
            if len(combined) > 1 and key not in seen_groups:
                seen_groups.add(key)
                candidates.append({"reason": "normalized_match", "entities": list(key)})
                if len(candidates) >= limit:
                    return candidates

    # 3. High similarity within token/prefix buckets (bounded for speed)
    buckets: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for canon in canon_keys:
        if len(canon) < 5:
            continue
        rep = by_canonical[canon][0]
        tokens = [t for t in canon.split() if len(t) >= 4]
        bucket_keys = {f"p:{canon[:4]}"} | {f"t:{t}" for t in tokens[:4]}
        for bk in bucket_keys:
            buckets[bk].append((canon, rep))

    compared_pairs: set[tuple[str, str]] = set()
    for items in buckets.values():
        if len(items) < 2 or len(items) > 40:
            continue
        for i in range(len(items)):
            c1, r1 = items[i]
            for j in range(i + 1, len(items)):
                c2, r2 = items[j]
                if c1 == c2:
                    continue
                pair_key = (min(r1, r2), max(r1, r2))
                if pair_key in compared_pairs:
                    continue
                compared_pairs.add(pair_key)
                ratio = difflib.SequenceMatcher(None, c1, c2).ratio()
                if ratio >= 0.88:
                    key = tuple(sorted((r1, r2)))
                    if key not in seen_groups:
                        seen_groups.add(key)
                        candidates.append(
                            {
                                "reason": "high_similarity",
                                "entities": list(key),
                            }
                        )
                        if len(candidates) >= limit:
                            return candidates

    return candidates


def _technical_density_score(text: str) -> int:
    score = 0
    score += len(_TECH_UNIT_RE.findall(text)) * 2
    score += len(_R_VALUE_RE.findall(text)) * 2
    score += len(_NUMBERED_STEP_RE.findall(text))
    score += len(_CAUTION_RE.findall(text)) * 2
    score += min(text.count("|"), 20) // 2
    return score


def _build_review_samples(
    *,
    sample_size: int,
    seed: int,
    pool_ids: list[str],
    text_chunks: dict[str, dict[str, Any]],
    entities_by_chunk: dict[str, list[dict[str, Any]]],
    rels_by_chunk: dict[str, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    if sample_size <= 0 or not pool_ids:
        return []

    rng = random.Random(seed)
    pool_set = set(pool_ids)

    covered_ids: list[str] = []
    uncovered_ids: list[str] = []
    for cid in pool_ids:
        if entities_by_chunk.get(cid) or rels_by_chunk.get(cid):
            covered_ids.append(cid)
        else:
            uncovered_ids.append(cid)

    chosen: list[tuple[str, str]] = []  # (bucket, chunk_id)
    chosen_set: set[str] = set()

    # ~50% high technical-density covered chunks
    tech_target = max(1, sample_size // 2) if covered_ids else 0
    if tech_target > 0:
        scored = sorted(
            covered_ids,
            key=lambda cid: (
                -_technical_density_score(str(text_chunks[cid].get("content", ""))),
                cid,
            ),
        )
        top_window = scored[: max(tech_target, tech_target * 2)]
        picked_tech = rng.sample(top_window, k=min(tech_target, len(top_window)))
        for cid in picked_tech:
            chosen.append(("technical_dense", cid))
            chosen_set.add(cid)

    # ~20% uncovered chunks if any exist and sample_size allows
    uncovered_target = (
        max(1, sample_size // 5)
        if uncovered_ids and len(chosen) < sample_size
        else 0
    )
    if uncovered_target > 0:
        picked_uncovered = rng.sample(
            uncovered_ids, k=min(uncovered_target, len(uncovered_ids), sample_size - len(chosen))
        )
        for cid in picked_uncovered:
            chosen.append(("uncovered", cid))
            chosen_set.add(cid)

    # Remainder evenly spaced across remaining chunks ordered by (doc_id, order_index, cid)
    remaining_needed = sample_size - len(chosen)
    if remaining_needed > 0:
        remaining = [cid for cid in pool_ids if cid not in chosen_set and cid in pool_set]
        remaining.sort(
            key=lambda cid: (
                str(text_chunks[cid].get("full_doc_id", "")),
                int(text_chunks[cid].get("chunk_order_index", 0) or 0),
                cid,
            )
        )
        if len(remaining) <= remaining_needed:
            for cid in remaining:
                chosen.append(("spread", cid))
                chosen_set.add(cid)
        else:
            step = len(remaining) / remaining_needed
            for i in range(remaining_needed):
                idx = min(int(i * step), len(remaining) - 1)
                cid = remaining[idx]
                if cid not in chosen_set:
                    chosen.append(("spread", cid))
                    chosen_set.add(cid)

    samples: list[dict[str, Any]] = []
    for bucket, cid in chosen:
        chunk_entry = text_chunks.get(cid, {})
        content = str(chunk_entry.get("content", ""))
        samples.append(
            {
                "bucket": bucket,
                "chunk_id": cid,
                "doc_id": str(chunk_entry.get("full_doc_id", "")),
                "file_path": str(chunk_entry.get("file_path", "")),
                "technical_score": _technical_density_score(content),
                "content": content,
                "entities": entities_by_chunk.get(cid, []),
                "relationships": rels_by_chunk.get(cid, []),
            }
        )
    return samples


def _inspect_lightrag(
    settings: Settings,
    doc_id_filter: str | None,
    *,
    sample_size: int,
    seed: int,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[Finding]]:
    findings: list[Finding] = []
    store_dir = settings.lightrag_store_dir

    initialized = store_dir.is_dir() and any(
        p.is_file() and not p.name.startswith(".") for p in store_dir.iterdir()
    )
    if not initialized:
        findings.append(
            Finding(
                severity="warning",
                category="lightrag",
                message=f"LightRAG store is not initialized at {store_dir}.",
                details={"store_dir": str(store_dir)},
            )
        )
        return {
            "store_initialized": False,
            "text_chunks_total": 0,
            "text_chunk_schemes": {},
            "vdb_chunks_count": 0,
            "vdb_entities_count": 0,
            "vdb_relationships_count": 0,
            "embedding_dims": {
                "vdb_chunks": None,
                "vdb_entities": None,
                "vdb_relationships": None,
            },
            "unembedded_chunk_ids_count": 0,
            "unembedded_chunk_ids_sample": [],
            "dangling_vdb_chunk_ids_count": 0,
            "dangling_vdb_chunk_ids_sample": [],
            "graph_nodes_count": 0,
            "graph_edges_count": 0,
            "entity_chunks_kv_count": 0,
            "relation_chunks_kv_count": 0,
            "dangling_source_ids_count": 0,
            "dangling_source_ids_sample": [],
            "empty_description_entities_count": 0,
            "empty_description_relationships_count": 0,
            "embedded_chunks_count": 0,
            "covered_chunks_count": 0,
            "chunk_coverage_pct": 0.0,
            "uncovered_chunks_sample": [],
            "entity_type_counts": {},
            "orphan_nodes_count": 0,
            "orphan_nodes_sample": [],
            "top_hub_nodes": [],
            "duplicate_entity_candidates": [],
        }, [], findings

    text_chunks_raw, _ = _read_json_safe(
        store_dir / "kv_store_text_chunks.json", category="lightrag", findings=findings
    )
    entity_chunks_raw, _ = _read_json_safe(
        store_dir / "kv_store_entity_chunks.json", category="lightrag", findings=findings
    )
    relation_chunks_raw, _ = _read_json_safe(
        store_dir / "kv_store_relation_chunks.json", category="lightrag", findings=findings
    )
    vdb_chunks_raw, _ = _read_json_safe(
        store_dir / "vdb_chunks.json", category="lightrag", findings=findings
    )
    vdb_entities_raw, _ = _read_json_safe(
        store_dir / "vdb_entities.json", category="lightrag", findings=findings
    )
    vdb_rels_raw, _ = _read_json_safe(
        store_dir / "vdb_relationships.json", category="lightrag", findings=findings
    )

    all_text_chunks: dict[str, dict[str, Any]] = (
        {k: v for k, v in text_chunks_raw.items() if isinstance(v, dict)}
        if isinstance(text_chunks_raw, dict)
        else {}
    )

    if doc_id_filter:
        text_chunks = {
            cid: entry
            for cid, entry in all_text_chunks.items()
            if entry.get("full_doc_id") == doc_id_filter
            or cid.startswith(f"{doc_id_filter}-")
        }
    else:
        text_chunks = all_text_chunks

    scheme_counts: Counter[str] = Counter()
    for cid in text_chunks:
        if cid.startswith("chunk-"):
            scheme_counts["chunk-*"] += 1
        elif "-chunk-" in cid:
            scheme_counts["<doc_id>-chunk-*"] += 1
        else:
            scheme_counts["other"] += 1

    # Check VDBs & embedding dims
    embedding_dims: dict[str, int | None] = {}
    vdb_map = {
        "vdb_chunks": vdb_chunks_raw,
        "vdb_entities": vdb_entities_raw,
        "vdb_relationships": vdb_rels_raw,
    }
    for vname, vraw in vdb_map.items():
        dim: int | None = None
        if isinstance(vraw, dict) and vraw.get("embedding_dim") is not None:
            try:
                dim = int(vraw["embedding_dim"])
            except (TypeError, ValueError):
                dim = None
        embedding_dims[vname] = dim
        if dim is not None and dim != EXPECTED_EMBEDDING_DIM:
            findings.append(
                Finding(
                    severity="error",
                    category="lightrag",
                    message=(
                        f"{vname}.json embedding_dim={dim} does not match "
                        f"expected {EXPECTED_EMBEDDING_DIM}."
                    ),
                    details={"file": f"{vname}.json", "embedding_dim": dim},
                )
            )

    def _vdb_entries(vraw: Any) -> list[dict[str, Any]]:
        if isinstance(vraw, dict) and isinstance(vraw.get("data"), list):
            return [item for item in vraw["data"] if isinstance(item, dict)]
        return []

    vdb_chunk_entries = _vdb_entries(vdb_chunks_raw)
    if doc_id_filter:
        vdb_chunk_entries = [
            e
            for e in vdb_chunk_entries
            if e.get("full_doc_id") == doc_id_filter
            or str(e.get("__id__", "")) in text_chunks
        ]

    vdb_entity_entries = _vdb_entries(vdb_entities_raw)
    vdb_rel_entries = _vdb_entries(vdb_rels_raw)

    vdb_chunk_ids = {
        str(e.get("__id__", "")) for e in vdb_chunk_entries if e.get("__id__")
    }
    text_chunk_ids = set(text_chunks.keys())

    unembedded_ids = sorted(text_chunk_ids - vdb_chunk_ids)
    dangling_vdb_ids = sorted(vdb_chunk_ids - text_chunk_ids)

    if unembedded_ids:
        unembedded_schemes = Counter(
            "chunk-*"
            if cid.startswith("chunk-")
            else ("<doc_id>-chunk-*" if "-chunk-" in cid else "other")
            for cid in unembedded_ids
        )
        findings.append(
            Finding(
                severity="warning",
                category="lightrag",
                message=(
                    f"{len(unembedded_ids)} chunk(s) in kv_store_text_chunks.json "
                    f"are missing from vdb_chunks.json ({dict(unembedded_schemes)})."
                ),
                details={
                    "unembedded_count": len(unembedded_ids),
                    "schemes": dict(unembedded_schemes),
                    "sample": unembedded_ids[:10],
                },
            )
        )

    if dangling_vdb_ids:
        findings.append(
            Finding(
                severity="error",
                category="lightrag",
                message=(
                    f"{len(dangling_vdb_ids)} vector(s) in vdb_chunks.json reference "
                    "missing text chunks."
                ),
                details={"dangling_vdb_chunk_ids": dangling_vdb_ids[:10]},
            )
        )

    # Parse GraphML
    nodes_raw, edges_raw, graph_exists = _parse_graphml(
        store_dir / "graph_chunk_entity_relation.graphml", findings
    )

    if doc_id_filter:
        nodes = {
            nid: attrs
            for nid, attrs in nodes_raw.items()
            if any(sid in text_chunk_ids for sid in _split_source_ids(attrs.get("source_id")))
        }
        edges = [
            attrs
            for attrs in edges_raw
            if any(sid in text_chunk_ids for sid in _split_source_ids(attrs.get("source_id")))
        ]
    else:
        nodes = nodes_raw
        edges = edges_raw

    if graph_exists and not doc_id_filter:
        if len(nodes) != len(vdb_entity_entries) or len(edges) != len(vdb_rel_entries):
            findings.append(
                Finding(
                    severity="warning",
                    category="lightrag",
                    message=(
                        f"GraphML vs VDB count mismatch: GraphML has {len(nodes)} nodes / "
                        f"{len(edges)} edges, while VDB has {len(vdb_entity_entries)} entities / "
                        f"{len(vdb_rel_entries)} relationships."
                    ),
                    details={
                        "graph_nodes": len(nodes),
                        "vdb_entities": len(vdb_entity_entries),
                        "graph_edges": len(edges),
                        "vdb_relationships": len(vdb_rel_entries),
                    },
                )
            )

    # Inspect source_id integrity, coverage, empty descriptions, degrees
    dangling_source_ids: set[str] = set()
    empty_desc_entities = 0
    empty_desc_rels = 0
    entity_type_counts: Counter[str] = Counter()
    entities_by_chunk: dict[str, list[dict[str, Any]]] = defaultdict(list)
    rels_by_chunk: dict[str, list[dict[str, Any]]] = defaultdict(list)
    covered_chunk_ids: set[str] = set()

    for nid, attrs in nodes.items():
        etype = str(attrs.get("entity_type") or "unknown")
        entity_type_counts[etype] += 1
        desc = str(attrs.get("description") or "").strip()
        if not desc:
            empty_desc_entities += 1
        sids = _split_source_ids(attrs.get("source_id"))
        for sid in sids:
            if sid not in all_text_chunks:
                dangling_source_ids.add(sid)
            if sid in text_chunk_ids:
                covered_chunk_ids.add(sid)
                entities_by_chunk[sid].append(
                    {
                        "entity_name": str(attrs.get("entity_name") or nid),
                        "entity_type": etype,
                        "description": desc,
                    }
                )

    degrees: Counter[str] = Counter({nid: 0 for nid in nodes})
    for attrs in edges:
        src = str(attrs.get("src_id") or "")
        tgt = str(attrs.get("tgt_id") or "")
        if src in degrees:
            degrees[src] += 1
        if tgt in degrees:
            degrees[tgt] += 1
        desc = str(attrs.get("description") or "").strip()
        if not desc:
            empty_desc_rels += 1
        sids = _split_source_ids(attrs.get("source_id"))
        for sid in sids:
            if sid not in all_text_chunks:
                dangling_source_ids.add(sid)
            if sid in text_chunk_ids:
                covered_chunk_ids.add(sid)
                rels_by_chunk[sid].append(
                    {
                        "src_id": src,
                        "tgt_id": tgt,
                        "keywords": str(attrs.get("keywords") or ""),
                        "weight": str(attrs.get("weight") or ""),
                        "description": desc,
                    }
                )

    dangling_sorted = sorted(dangling_source_ids)
    if dangling_sorted:
        findings.append(
            Finding(
                severity="error",
                category="lightrag",
                message=(
                    f"{len(dangling_sorted)} GraphML source_id(s) do not exist in "
                    "kv_store_text_chunks.json."
                ),
                details={"dangling_source_ids": dangling_sorted[:10]},
            )
        )

    if empty_desc_entities > 0 or empty_desc_rels > 0:
        findings.append(
            Finding(
                severity="warning",
                category="lightrag",
                message=(
                    f"Empty descriptions found: {empty_desc_entities} entity/entities, "
                    f"{empty_desc_rels} relationship(s)."
                ),
                details={
                    "empty_description_entities": empty_desc_entities,
                    "empty_description_relationships": empty_desc_rels,
                },
            )
        )

    # Chunk coverage over embedded chunks (fallback to text_chunk_ids if no vdb_chunks)
    coverage_pool = (
        sorted(vdb_chunk_ids & text_chunk_ids) if vdb_chunk_ids else sorted(text_chunk_ids)
    )
    covered_in_pool = [cid for cid in coverage_pool if cid in covered_chunk_ids]
    uncovered_in_pool = [cid for cid in coverage_pool if cid not in covered_chunk_ids]
    coverage_pct = (
        round((len(covered_in_pool) / len(coverage_pool)) * 100.0, 2)
        if coverage_pool
        else 0.0
    )

    if len(coverage_pool) >= 5 and coverage_pct < 70.0:
        findings.append(
            Finding(
                severity="warning",
                category="lightrag",
                message=(
                    f"Low KG chunk coverage: {len(covered_in_pool)}/{len(coverage_pool)} "
                    f"embedded chunks ({coverage_pct}%) produced entities or relationships."
                ),
                details={
                    "covered_chunks": len(covered_in_pool),
                    "embedded_chunks": len(coverage_pool),
                    "chunk_coverage_pct": coverage_pct,
                },
            )
        )

    uncovered_sample = [
        {
            "chunk_id": cid,
            "doc_id": str(text_chunks[cid].get("full_doc_id", "")),
            "snippet": str(text_chunks[cid].get("content", ""))[:160].replace("\n", " "),
        }
        for cid in uncovered_in_pool[:10]
    ]

    orphan_nodes = sorted(
        str(nodes[nid].get("entity_name") or nid)
        for nid, deg in degrees.items()
        if deg == 0
    )
    if orphan_nodes:
        orphan_ratio = len(orphan_nodes) / len(nodes) if nodes else 0.0
        sev: Literal["warning", "info"] = (
            "warning" if len(nodes) >= 10 and orphan_ratio > 0.30 else "info"
        )
        findings.append(
            Finding(
                severity=sev,
                category="lightrag",
                message=f"{len(orphan_nodes)}/{len(nodes)} graph node(s) have degree 0 (no relationships).",
                details={"orphan_nodes_sample": orphan_nodes[:15]},
            )
        )

    top_hubs = [
        {
            "entity_name": str(nodes[nid].get("entity_name") or nid),
            "degree": deg,
            "entity_type": str(nodes[nid].get("entity_type") or "unknown"),
        }
        for nid, deg in sorted(degrees.items(), key=lambda kv: (-kv[1], kv[0]))[:10]
        if deg > 0
    ]

    duplicate_candidates = _find_duplicate_entities(
        [str(attrs.get("entity_name") or nid) for nid, attrs in nodes.items()]
    )
    if duplicate_candidates:
        dup_sev: Literal["warning", "info"] = (
            "warning" if len(duplicate_candidates) >= 5 else "info"
        )
        findings.append(
            Finding(
                severity=dup_sev,
                category="lightrag",
                message=(
                    f"Detected {len(duplicate_candidates)} potential near-duplicate "
                    "entity group(s)."
                ),
                details={"duplicate_entity_candidates": duplicate_candidates[:10]},
            )
        )

    samples = _build_review_samples(
        sample_size=sample_size,
        seed=seed,
        pool_ids=coverage_pool,
        text_chunks=text_chunks,
        entities_by_chunk=entities_by_chunk,
        rels_by_chunk=rels_by_chunk,
    )

    entity_chunks_kv_count = (
        len(entity_chunks_raw) if isinstance(entity_chunks_raw, dict) else 0
    )
    relation_chunks_kv_count = (
        len(relation_chunks_raw) if isinstance(relation_chunks_raw, dict) else 0
    )

    summary = {
        "store_initialized": True,
        "text_chunks_total": len(text_chunks),
        "text_chunk_schemes": dict(scheme_counts),
        "vdb_chunks_count": len(vdb_chunk_entries),
        "vdb_entities_count": len(vdb_entity_entries),
        "vdb_relationships_count": len(vdb_rel_entries),
        "embedding_dims": embedding_dims,
        "unembedded_chunk_ids_count": len(unembedded_ids),
        "unembedded_chunk_ids_sample": unembedded_ids[:10],
        "dangling_vdb_chunk_ids_count": len(dangling_vdb_ids),
        "dangling_vdb_chunk_ids_sample": dangling_vdb_ids[:10],
        "graph_nodes_count": len(nodes),
        "graph_edges_count": len(edges),
        "entity_chunks_kv_count": entity_chunks_kv_count,
        "relation_chunks_kv_count": relation_chunks_kv_count,
        "dangling_source_ids_count": len(dangling_sorted),
        "dangling_source_ids_sample": dangling_sorted[:10],
        "empty_description_entities_count": empty_desc_entities,
        "empty_description_relationships_count": empty_desc_rels,
        "embedded_chunks_count": len(coverage_pool),
        "covered_chunks_count": len(covered_in_pool),
        "chunk_coverage_pct": coverage_pct,
        "uncovered_chunks_sample": uncovered_sample,
        "entity_type_counts": dict(entity_type_counts.most_common()),
        "orphan_nodes_count": len(orphan_nodes),
        "orphan_nodes_sample": orphan_nodes[:15],
        "top_hub_nodes": top_hubs,
        "duplicate_entity_candidates": duplicate_candidates,
    }
    return summary, samples, findings


def audit_ingest(
    settings: Settings | None = None,
    *,
    doc_id: str | None = None,
    sample_size: int = 10,
    seed: int = 42,
) -> AuditReport:
    """Run a read-only, offline audit of FTS5, normalized sources, and LightRAG stores."""
    cfg = settings if settings is not None else load_settings()
    doc_filter = doc_id.strip() if isinstance(doc_id, str) and doc_id.strip() else None

    fts_summary, fts_docs, fts_findings = _inspect_fts(cfg, doc_filter)
    sources_summary, sources_findings = _inspect_sources(cfg, fts_docs, doc_filter)
    parity_rows, parity_findings = _inspect_status_parity(cfg, fts_docs, doc_filter)
    lightrag_summary, samples, lightrag_findings = _inspect_lightrag(
        cfg, doc_filter, sample_size=sample_size, seed=seed
    )

    findings = [*fts_findings, *sources_findings, *parity_findings, *lightrag_findings]
    if any(f.severity == "error" for f in findings):
        status: Literal["ok", "warn", "fail"] = "fail"
    elif any(f.severity == "warning" for f in findings):
        status = "warn"
    else:
        status = "ok"

    return AuditReport(
        status=status,
        data_dir=str(cfg.data_dir),
        doc_id_filter=doc_filter,
        sources=sources_summary,
        fts=fts_summary,
        status_parity=parity_rows,
        lightrag=lightrag_summary,
        samples=samples,
        findings=findings,
    )


def format_text_report(report: AuditReport) -> str:
    """Render a concise human-readable summary of an AuditReport."""
    lines: list[str] = [
        f"OGR Ingest Audit: {report.status.upper()} (data_dir={report.data_dir})",
    ]
    if report.doc_id_filter:
        lines.append(f"Filter: doc_id={report.doc_id_filter}")

    src = report.sources
    lines.append(
        f"Sources: registered={src['registered_docs']} on_disk={src['source_files_on_disk']} "
        f"missing={len(src['missing_source_files'])} orphan={len(src['orphan_source_files'])}"
    )

    fts = report.fts
    lines.append(
        f"FTS5: db_exists={fts['db_exists']} docs={fts['doc_count']} chunks={fts['chunk_count']} "
        f"blank_headers={fts['blank_header_chunks']} ({fts['blank_header_pct']}%) "
        f"len[min/p50/max]={fts['length_min']}/{fts['length_p50']}/{fts['length_max']}"
    )

    if report.status_parity:
        lines.append("Ingestion Parity:")
        for row in report.status_parity:
            agent_desc = (
                f"{row['agent_status']} ({row['agent_completed_batches']}/{row['agent_total_batches']})"
                if row["agent_status"]
                else "none"
            )
            lines.append(
                f"  - {row['doc_id']} ({row['source_file']}): fts={row['fts_chunks']} "
                f"cloud={row['cloud_status'] or 'none'} agent={agent_desc}"
            )

    lr = report.lightrag
    lines.append(
        f"LightRAG: initialized={lr['store_initialized']} text_chunks={lr['text_chunks_total']} "
        f"vdb_chunks={lr['vdb_chunks_count']} nodes={lr['graph_nodes_count']} "
        f"edges={lr['graph_edges_count']} coverage={lr['covered_chunks_count']}/{lr['embedded_chunks_count']} "
        f"({lr['chunk_coverage_pct']}%) orphans={lr['orphan_nodes_count']} "
        f"dup_groups={len(lr['duplicate_entity_candidates'])}"
    )

    if report.findings:
        lines.append(f"Findings ({len(report.findings)}):")
        for f in report.findings:
            lines.append(f"  [{f.severity.upper()}] ({f.category}) {f.message}")
    else:
        lines.append("Findings: none")

    if report.samples:
        lines.append(f"Review Samples ({len(report.samples)}):")
        for s in report.samples:
            lines.append(
                f"  - {s['chunk_id']} [{s['bucket']}] score={s['technical_score']} "
                f"entities={len(s['entities'])} rels={len(s['relationships'])}"
            )

    return "\n".join(lines)


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m ingest.audit",
        description="Read-only, offline quality and parity audit for ogr ingested corpora.",
    )
    parser.add_argument(
        "--doc-id",
        default=None,
        help="Optional 12-hex doc_id to filter the audit and review samples.",
    )
    parser.add_argument(
        "--sample",
        type=int,
        default=10,
        help="Number of stratified chunks to export for semantic review (default: 10).",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=42,
        help="Random seed for reproducible review sampling (default: 42).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Emit the full audit report (including review samples) as JSON.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Optional path to write the report output.",
    )
    parser.add_argument(
        "--fail-on-error",
        action="store_true",
        help="Exit with code 1 if any finding has severity 'error'.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_arg_parser()
    args = parser.parse_args(argv)
    if args.sample < 0:
        parser.error("--sample must be >= 0")

    report = audit_ingest(
        doc_id=args.doc_id,
        sample_size=args.sample,
        seed=args.seed,
    )
    rendered = (
        json.dumps(report.to_dict(), indent=2, ensure_ascii=False)
        if args.as_json
        else format_text_report(report)
    )

    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered + "\n", encoding="utf-8")
    else:
        print(rendered)

    if args.fail_on_error and report.status == "fail":
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
