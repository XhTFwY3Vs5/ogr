"""Multi-format document parser and provenance-tagged Markdown normalizer."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
from pathlib import Path
import posixpath
import re
import urllib.parse
import warnings
import xml.etree.ElementTree as ET
import zipfile

from bs4 import BeautifulSoup, ProcessingInstruction, XMLParsedAsHTMLWarning
from docx import Document
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph
from markdownify import markdownify
import pymupdf4llm

SUPPORTED_EXTENSIONS: frozenset[str] = frozenset(
    {".txt", ".md", ".pdf", ".html", ".htm", ".docx", ".epub"}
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


def _html_to_markdown(raw_html: str | bytes, *, prefer_body: bool = False) -> str:
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)
        soup = BeautifulSoup(raw_html, "html.parser")

    for pi in soup.find_all(string=lambda text: isinstance(text, ProcessingInstruction)):
        pi.extract()

    tags_to_remove = ["script", "style", "noscript"]
    if prefer_body:
        tags_to_remove.append("head")
    for tag in soup(tags_to_remove):
        tag.decompose()

    target = (soup.body or soup) if prefer_body else soup
    converted = markdownify(str(target), heading_style="ATX")
    normalized = converted.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = re.sub(r"\n{3,}", "\n\n", normalized)
    return cleaned.strip()


def _parse_html(file_path: Path) -> str:
    try:
        raw_html = file_path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"HTML file is not valid UTF-8: {file_path.name}") from exc

    return _html_to_markdown(raw_html)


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


def _xml_local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _resolve_zip_member(
    raw_path: str,
    member_names: set[str],
    member_names_lower: dict[str, str],
    base_dir: str = "",
) -> str | None:
    path_part = raw_path.split("#", 1)[0].split("?", 1)[0]
    decoded = urllib.parse.unquote(path_part).replace("\\", "/").strip()
    if not decoded or decoded.startswith("/"):
        return None

    joined = posixpath.join(base_dir, decoded) if base_dir else decoded
    normalized = posixpath.normpath(joined)
    if normalized in {"", ".", ".."} or normalized.startswith("../") or normalized.startswith("/"):
        return None

    if normalized in member_names:
        return normalized
    return member_names_lower.get(normalized.lower())


def _is_epub_html_item(media_type: str, href: str) -> bool:
    lowered_type = media_type.strip().lower()
    if lowered_type in {"application/xhtml+xml", "text/html"}:
        return True
    if not lowered_type:
        path_part = href.split("#", 1)[0].split("?", 1)[0].lower()
        return path_part.endswith((".xhtml", ".html", ".htm"))
    return False


def _parse_epub(file_path: Path) -> str:
    try:
        zf_ctx = zipfile.ZipFile(file_path, "r")
    except (zipfile.BadZipFile, OSError) as exc:
        raise ValueError(f"Invalid EPUB archive: {file_path.name}") from exc

    with zf_ctx as zf:
        names = zf.namelist()
        member_names = set(names)
        member_names_lower = {name.lower(): name for name in names}

        container_member = _resolve_zip_member(
            "META-INF/container.xml", member_names, member_names_lower
        )
        if container_member is None:
            raise ValueError(f"EPUB missing META-INF/container.xml: {file_path.name}")

        try:
            container_root = ET.fromstring(zf.read(container_member))
        except ET.ParseError as exc:
            raise ValueError(f"Invalid EPUB container.xml: {file_path.name}") from exc

        opf_raw_path: str | None = None
        for el in container_root.iter():
            if _xml_local_name(el.tag) != "rootfile":
                continue
            full_path = (el.attrib.get("full-path") or "").strip()
            if not full_path:
                continue
            media_type = (el.attrib.get("media-type") or "").strip().lower()
            if media_type == "application/oebps-package+xml":
                opf_raw_path = full_path
                break
            if opf_raw_path is None:
                opf_raw_path = full_path

        if opf_raw_path is None:
            raise ValueError(f"EPUB container.xml missing OPF rootfile: {file_path.name}")

        opf_member = _resolve_zip_member(opf_raw_path, member_names, member_names_lower)
        if opf_member is None:
            raise ValueError(f"EPUB OPF package not found: {opf_raw_path}")

        try:
            opf_root = ET.fromstring(zf.read(opf_member))
        except ET.ParseError as exc:
            raise ValueError(f"Invalid EPUB OPF package: {file_path.name}") from exc

        manifest: dict[str, tuple[str, str, str]] = {}
        for el in opf_root.iter():
            if _xml_local_name(el.tag) == "item":
                item_id = el.attrib.get("id")
                href = el.attrib.get("href", "")
                media_type = el.attrib.get("media-type", "")
                properties = el.attrib.get("properties", "")
                if item_id:
                    manifest[item_id] = (href, media_type, properties)

        opf_dir = posixpath.dirname(opf_member)
        seen_members: set[str] = set()
        primary_members: list[str] = []
        nav_members: list[str] = []

        for el in opf_root.iter():
            if _xml_local_name(el.tag) != "itemref":
                continue
            idref = el.attrib.get("idref")
            if not idref or idref not in manifest:
                continue
            href, media_type, properties = manifest[idref]
            if not _is_epub_html_item(media_type, href):
                continue
            member = _resolve_zip_member(
                href, member_names, member_names_lower, base_dir=opf_dir
            )
            if member is None or member in seen_members:
                continue
            seen_members.add(member)
            if "nav" in properties.lower().split():
                nav_members.append(member)
            else:
                primary_members.append(member)

        sections = [
            md
            for member in primary_members
            if (md := _html_to_markdown(zf.read(member), prefer_body=True))
        ]
        if not sections:
            sections = [
                md
                for member in nav_members
                if (md := _html_to_markdown(zf.read(member), prefer_body=True))
            ]

    return "\n\n".join(sections).strip()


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
    if ext == ".epub":
        return _parse_epub(file_path)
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
