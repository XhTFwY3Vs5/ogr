"""Multi-format document parser and provenance-tagged Markdown normalizer."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
from pathlib import Path
import re

from bs4 import BeautifulSoup
from docx import Document
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph
from markdownify import markdownify
import pymupdf4llm

SUPPORTED_EXTENSIONS: frozenset[str] = frozenset(
    {".txt", ".md", ".pdf", ".html", ".htm", ".docx"}
)

_CHUNK_READ_BYTES = 65536
_MAX_STEM_LENGTH = 120


@dataclass(frozen=True)
class NormalizedDocument:
    """Normalized Markdown document with provenance metadata."""

    doc_id: str
    sha256: str
    source_file: str
    category: str
    ingested_at: str
    normalized_path: Path
    body: str
    full_markdown: str


def compute_sha256(file_path: Path) -> str:
    """Compute the lowercase hex SHA-256 digest of a file using chunked reads."""
    digest = hashlib.sha256()
    with file_path.open("rb") as handle:
        while chunk := handle.read(_CHUNK_READ_BYTES):
            digest.update(chunk)
    return digest.hexdigest()


def derive_doc_id(sha256_hex: str) -> str:
    """Derive deterministic 12-hex-character document ID from a SHA-256 digest."""
    return sha256_hex[:12]


def sanitize_filename(filename: str) -> str:
    """Sanitize a filename into a path-traversal-safe, non-empty stem."""
    normalized = filename.replace("\\", "/")
    segments = [part for part in normalized.split("/") if part and part not in {".", ".."}]
    raw_name = segments[-1] if segments else ""

    if raw_name.startswith(".") and "." not in raw_name[1:]:
        stem = raw_name[1:]
    else:
        stem = Path(raw_name).stem if raw_name else ""

    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", stem)
    cleaned = re.sub(r"_+", "_", cleaned).strip("._-")
    if not cleaned:
        return "document"
    return cleaned[:_MAX_STEM_LENGTH]


def infer_category(file_path: Path, inbox_dir: Path) -> str:
    """Infer category from the top-level subfolder under inbox_dir, defaulting to 'general'."""
    try:
        rel = file_path.resolve().relative_to(inbox_dir.resolve())
    except ValueError:
        return "general"
    if len(rel.parts) >= 2:
        return rel.parts[0]
    return "general"


def _parse_text_or_markdown(file_path: Path) -> str:
    try:
        text = file_path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"File is not valid UTF-8 text: {file_path.name}") from exc
    return text.replace("\r\n", "\n").replace("\r", "\n").strip()


def _parse_pdf(file_path: Path) -> str:
    markdown = pymupdf4llm.to_markdown(str(file_path))
    return markdown.replace("\r\n", "\n").strip()


def _parse_html(file_path: Path) -> str:
    try:
        raw_html = file_path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"HTML file is not valid UTF-8: {file_path.name}") from exc

    soup = BeautifulSoup(raw_html, "html.parser")
    for tag in soup(["script", "style"]):
        tag.decompose()

    converted = markdownify(str(soup), heading_style="ATX")
    cleaned = re.sub(r"\n{3,}", "\n\n", converted.replace("\r\n", "\n"))
    return cleaned.strip()


def _docx_heading_prefix(style_name: str) -> str:
    lowered = style_name.strip().lower()
    if lowered == "title":
        return "# "
    match = re.match(r"^heading\s+([1-6])$", lowered)
    if match:
        level = int(match.group(1))
        return f"{'#' * level} "
    return ""


def _render_docx_table(table: Table) -> str:
    rows: list[list[str]] = []
    for row in table.rows:
        cells = [
            re.sub(r"\s+", " ", cell.text.strip()).replace("|", "\\|")
            for cell in row.cells
        ]
        rows.append(cells)

    if not rows:
        return ""

    col_count = max(len(r) for r in rows)
    padded_rows = [r + [""] * (col_count - len(r)) for r in rows]
    header = padded_rows[0]
    separator = ["---"] * col_count

    lines = [
        "| " + " | ".join(header) + " |",
        "| " + " | ".join(separator) + " |",
    ]
    for data_row in padded_rows[1:]:
        lines.append("| " + " | ".join(data_row) + " |")
    return "\n".join(lines)


def _parse_docx(file_path: Path) -> str:
    doc = Document(str(file_path))
    blocks: list[str] = []

    for child in doc.element.body.iterchildren():
        if child.tag == qn("w:p"):
            para = Paragraph(child, doc)
            text = para.text.strip()
            if not text:
                continue
            style_name = para.style.name if para.style and para.style.name else ""
            prefix = _docx_heading_prefix(style_name)
            blocks.append(f"{prefix}{text}" if prefix else text)
        elif child.tag == qn("w:tbl"):
            table_md = _render_docx_table(Table(child, doc))
            if table_md:
                blocks.append(table_md)

    return "\n\n".join(blocks).strip()


def parse_to_markdown(file_path: Path) -> str:
    """Convert a supported input file into clean UTF-8 Markdown text."""
    ext = file_path.suffix.lower()
    if ext in {".txt", ".md"}:
        return _parse_text_or_markdown(file_path)
    if ext == ".pdf":
        return _parse_pdf(file_path)
    if ext in {".html", ".htm"}:
        return _parse_html(file_path)
    if ext == ".docx":
        return _parse_docx(file_path)
    raise ValueError(f"Unsupported file extension {ext!r} for {file_path.name}")


def _format_yaml_scalar(value: str) -> str:
    if value == "" or any(ch in value for ch in (":", "#", '"', "'", "\n", "\r", "{", "}", "[", "]")) or value != value.strip():
        escaped = value.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    return value


def _build_frontmatter(
    source_file: str,
    doc_id: str,
    ingested_at: str,
    category: str,
) -> str:
    lines = [
        "---",
        f"source_file: {_format_yaml_scalar(source_file)}",
        f"doc_id: {_format_yaml_scalar(doc_id)}",
        f"ingested_at: {_format_yaml_scalar(ingested_at)}",
        f"category: {_format_yaml_scalar(category)}",
        "---",
    ]
    return "\n".join(lines)


def normalize_document(
    file_path: Path,
    inbox_dir: Path,
    sources_dir: Path,
) -> NormalizedDocument:
    """Normalize a source document into provenance-tagged Markdown inside sources_dir."""
    sha256 = compute_sha256(file_path)
    doc_id = derive_doc_id(sha256)
    category = infer_category(file_path, inbox_dir)
    body = parse_to_markdown(file_path)
    ingested_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    frontmatter = _build_frontmatter(
        source_file=file_path.name,
        doc_id=doc_id,
        ingested_at=ingested_at,
        category=category,
    )
    full_markdown = f"{frontmatter}\n\n{body}\n" if body else f"{frontmatter}\n"

    sources_dir.mkdir(parents=True, exist_ok=True)
    resolved_sources = sources_dir.resolve()
    safe_stem = sanitize_filename(file_path.name)
    target = (resolved_sources / f"{doc_id}_{safe_stem}.md").resolve()
    if not target.is_relative_to(resolved_sources):
        raise ValueError(f"Resolved output path escapes sources_dir: {target}")

    target.write_text(full_markdown, encoding="utf-8")

    return NormalizedDocument(
        doc_id=doc_id,
        sha256=sha256,
        source_file=file_path.name,
        category=category,
        ingested_at=ingested_at,
        normalized_path=target,
        body=body,
        full_markdown=full_markdown,
    )
