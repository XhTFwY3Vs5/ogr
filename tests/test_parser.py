"""Unit tests for ingest.parser."""

from __future__ import annotations

from pathlib import Path
import re
import zipfile

from docx import Document
import pymupdf
import pytest

from ingest.parser import (
    SUPPORTED_EXTENSIONS,
    compute_sha256,
    derive_doc_id,
    infer_category,
    normalize_document,
    parse_to_markdown,
    sanitize_filename,
)


def _create_sample_docx(path: Path) -> None:
    doc = Document()
    doc.add_heading("Solar Framing Guide", level=1)
    doc.add_heading("Insulation Values", level=2)
    doc.add_paragraph("Use R-19 batt insulation in 2x6 wall cavities.")
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Assembly"
    table.cell(0, 1).text = "Value"
    table.cell(1, 0).text = "Wall"
    table.cell(1, 1).text = "R-19"
    doc.save(str(path))


def _create_sample_pdf(path: Path) -> None:
    pdf = pymupdf.open()
    page = pdf.new_page()
    page.insert_text((72, 72), "Field Water Purification\n")
    page.insert_text((72, 100), "Boil water for 1 minute at sea level or 3 minutes above 6,500 ft.")
    pdf.save(str(path))
    pdf.close()


def _create_sample_epub(path: Path) -> None:
    container_xml = """<?xml version="1.0" encoding="utf-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>"""

    content_opf = """<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:title>Off-Grid Reference</dc:title>
  </metadata>
  <manifest>
    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
    <item id="cover" href="cover.jpg" media-type="image/jpeg"/>
    <item id="ch_b" href="text/ch_b.xhtml" media-type="application/xhtml+xml"/>
    <item id="ch_2" href="text/chapter%202.xhtml" media-type="application/xhtml+xml"/>
    <item id="ch_2_notes" href="text/chapter%202.xhtml#notes" media-type="application/xhtml+xml"/>
  </manifest>
  <spine>
    <itemref idref="nav"/>
    <itemref idref="ch_b"/>
    <itemref idref="ch_2"/>
    <itemref idref="ch_2_notes"/>
  </spine>
</package>"""

    nav_xhtml = """<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml">
  <head><title>Table of Contents</title></head>
  <body>
    <nav>
      <h1>Navigation Only</h1>
      <ol><li><a href="text/ch_b.xhtml">Chapter B</a></li></ol>
    </nav>
  </body>
</html>"""

    ch_b_xhtml = """<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml">
  <head>
    <title>Ignored Head Title</title>
    <style>body { color: red; }</style>
    <script>alert('xss');</script>
  </head>
  <body>
    <h1>Chapter B: Solar Sizing</h1>
    <p>Size battery banks for 3 days of autonomy.</p>
  </body>
</html>"""

    ch_2_xhtml = """<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml">
  <head><title>Second Chapter Head Title</title></head>
  <body>
    <h2>Water Storage</h2>
    <table>
      <tr><th>Use</th><th>Gallons</th></tr>
      <tr><td>Drinking</td><td>14</td></tr>
    </table>
    <p id="notes">UniqueStorageMarker: rotate stored water every 6 months.</p>
  </body>
</html>"""

    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip")
        zf.writestr("META-INF/container.xml", container_xml)
        zf.writestr("OEBPS/content.opf", content_opf)
        zf.writestr("OEBPS/nav.xhtml", nav_xhtml)
        zf.writestr("OEBPS/cover.jpg", b"\xff\xd8\xff\xe0")
        zf.writestr("OEBPS/text/ch_b.xhtml", ch_b_xhtml)
        zf.writestr("OEBPS/text/chapter 2.xhtml", ch_2_xhtml)


def test_sha256_and_doc_id_are_deterministic(tmp_path: Path) -> None:
    sample = tmp_path / "notes.txt"
    sample.write_text("12-AWG copper conductor\n", encoding="utf-8")

    digest_a = compute_sha256(sample)
    digest_b = compute_sha256(sample)

    assert digest_a == digest_b
    assert len(digest_a) == 64
    doc_id = derive_doc_id(digest_a)
    assert re.fullmatch(r"[0-9a-f]{12}", doc_id)


def test_sanitize_filename_prevents_traversal() -> None:
    assert sanitize_filename("../../etc/passwd") == "passwd"
    assert sanitize_filename("..\\..\\secret\\guide (v2).pdf") == "guide_v2"
    assert sanitize_filename("...") == "document"
    assert sanitize_filename("R-19_framing.specs.md") == "R-19_framing.specs"


def test_infer_category_from_inbox_subfolders(tmp_path: Path) -> None:
    inbox = tmp_path / "inbox"
    (inbox / "medical" / "nested").mkdir(parents=True)

    root_file = inbox / "readme.txt"
    med_file = inbox / "medical" / "triage.md"
    nested_file = inbox / "medical" / "nested" / "dosage.txt"

    assert infer_category(root_file, inbox) == "general"
    assert infer_category(med_file, inbox) == "medical"
    assert infer_category(nested_file, inbox) == "medical"


def test_parse_all_five_formats(tmp_path: Path) -> None:
    txt_file = tmp_path / "sample.txt"
    txt_file.write_text("Plain text dosing note.\r\n", encoding="utf-8")
    assert parse_to_markdown(txt_file) == "Plain text dosing note."

    md_file = tmp_path / "sample.md"
    md_file.write_text("# Title\n\n## Section\nBody text.\n", encoding="utf-8")
    assert "## Section" in parse_to_markdown(md_file)

    html_file = tmp_path / "sample.html"
    html_file.write_text(
        """
        <html>
          <head>
            <style>body { color: red; }</style>
            <script>alert('xss');</script>
          </head>
          <body>
            <h2>Water Treatment</h2>
            <table>
              <tr><th>Method</th><th>Duration</th></tr>
              <tr><td>Boiling</td><td>1 min</td></tr>
            </table>
          </body>
        </html>
        """,
        encoding="utf-8",
    )
    html_md = parse_to_markdown(html_file)
    assert "alert('xss')" not in html_md
    assert "color: red" not in html_md
    assert "## Water Treatment" in html_md
    assert "Boiling" in html_md and "|" in html_md

    docx_file = tmp_path / "sample.docx"
    _create_sample_docx(docx_file)
    docx_md = parse_to_markdown(docx_file)
    assert "# Solar Framing Guide" in docx_md
    assert "## Insulation Values" in docx_md
    assert "| Assembly | Value |" in docx_md
    assert "| Wall | R-19 |" in docx_md

    pdf_file = tmp_path / "sample.pdf"
    _create_sample_pdf(pdf_file)
    pdf_md = parse_to_markdown(pdf_file)
    assert "Field Water Purification" in pdf_md
    assert "Boil water" in pdf_md


def test_parse_unsupported_extension_raises(tmp_path: Path) -> None:
    bad = tmp_path / "archive.zip"
    bad.write_bytes(b"PK\x03\x04")
    with pytest.raises(ValueError, match="Unsupported file extension"):
        parse_to_markdown(bad)


def test_normalize_document_writes_frontmatter_and_stays_in_sources_dir(
    tmp_path: Path,
) -> None:
    inbox = tmp_path / "inbox"
    sources = tmp_path / "data" / "sources"
    (inbox / "medical").mkdir(parents=True)

    src = inbox / "medical" / "field guide (v1).txt"
    src.write_text("## Trauma\nApply direct pressure.", encoding="utf-8")

    result = normalize_document(src, inbox, sources)

    assert result.category == "medical"
    assert result.source_file == "field guide (v1).txt"
    assert len(result.doc_id) == 12
    assert result.normalized_path.parent == sources.resolve()
    assert result.normalized_path.name == f"{result.doc_id}_field_guide_v1.md"
    assert result.normalized_path.is_file()

    content = result.normalized_path.read_text(encoding="utf-8")
    assert content.startswith("---\n")
    assert 'source_file: "field guide (v1).txt"' in content or "source_file: field guide (v1).txt" in content
    assert f"doc_id: {result.doc_id}" in content
    assert "category: medical" in content
    assert re.search(r'ingested_at: "?\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z"?', content)
    assert "## Trauma" in content


def test_parse_epub_respects_spine_order_and_deduplicates_fragments(tmp_path: Path) -> None:
    assert ".epub" in SUPPORTED_EXTENSIONS

    epub_file = tmp_path / "manual.epub"
    _create_sample_epub(epub_file)
    epub_md = parse_to_markdown(epub_file)

    assert "# Chapter B: Solar Sizing" in epub_md
    assert "## Water Storage" in epub_md
    assert "| Use | Gallons |" in epub_md
    assert "| Drinking | 14 |" in epub_md
    assert epub_md.index("Chapter B: Solar Sizing") < epub_md.index("Water Storage")
    assert epub_md.count("UniqueStorageMarker") == 1
    assert "Ignored Head Title" not in epub_md
    assert "Second Chapter Head Title" not in epub_md
    assert "Navigation Only" not in epub_md
    assert "alert('xss')" not in epub_md
    assert "color: red" not in epub_md
    assert "xml version" not in epub_md


def test_parse_epub_rejects_corrupt_or_missing_container(tmp_path: Path) -> None:
    corrupt_epub = tmp_path / "corrupt.epub"
    corrupt_epub.write_bytes(b"not a zip archive")
    with pytest.raises(ValueError, match="Invalid EPUB archive"):
        parse_to_markdown(corrupt_epub)

    missing_container = tmp_path / "missing_container.epub"
    with zipfile.ZipFile(missing_container, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip")
    with pytest.raises(ValueError, match="META-INF/container.xml"):
        parse_to_markdown(missing_container)


def test_normalize_epub_document_writes_frontmatter(tmp_path: Path) -> None:
    inbox = tmp_path / "inbox"
    sources = tmp_path / "data" / "sources"
    (inbox / "energy").mkdir(parents=True)

    src = inbox / "energy" / "solar handbook.epub"
    _create_sample_epub(src)

    result = normalize_document(src, inbox, sources)

    assert result.category == "energy"
    assert result.source_file == "solar handbook.epub"
    assert result.normalized_path.parent == sources.resolve()
    assert result.normalized_path.name == f"{result.doc_id}_solar_handbook.md"
    content = result.normalized_path.read_text(encoding="utf-8")
    assert content.startswith("---\n")
    assert "category: energy" in content
    assert "# Chapter B: Solar Sizing" in content
