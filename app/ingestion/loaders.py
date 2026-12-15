from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import pymupdf
from bs4 import BeautifulSoup
from docx import Document
from markdownify import markdownify as html_to_markdown

from app.privacy.logging_utils import get_logger

logger = get_logger(__name__)


@dataclass
class LoadedDocument:
    doc_id: str
    text: str
    page_texts: list[str]
    used_ocr: bool = False


def load_document(path: Path, doc_id: str, openai_client=None) -> LoadedDocument:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return _load_pdf(path, doc_id, openai_client=openai_client)
    if suffix == ".docx":
        return _load_docx(path, doc_id)
    if suffix in {".md", ".markdown"}:
        return _load_markdown(path, doc_id)
    if suffix in {".html", ".htm"}:
        return _load_html(path, doc_id)
    raise ValueError(f"Unsupported document format: {path.name}")


def _load_markdown(path: Path, doc_id: str) -> LoadedDocument:
    text = path.read_text(encoding="utf-8")
    return LoadedDocument(doc_id=doc_id, text=text, page_texts=[text])


def _load_html(path: Path, doc_id: str) -> LoadedDocument:
    raw = path.read_text(encoding="utf-8")
    soup = BeautifulSoup(raw, "lxml")
    for tag in soup(["script", "style"]):
        tag.decompose()
    text = html_to_markdown(str(soup), heading_style="ATX")
    text = _normalize_whitespace(text)
    return LoadedDocument(doc_id=doc_id, text=text, page_texts=[text])


def _load_docx(path: Path, doc_id: str) -> LoadedDocument:
    document = Document(str(path))
    parts: list[str] = []
    for paragraph in document.paragraphs:
        line = paragraph.text.strip()
        if line:
            parts.append(line)
    for table in document.tables:
        parts.append(_table_to_markdown(table))
    text = "\n\n".join(parts)
    return LoadedDocument(doc_id=doc_id, text=text, page_texts=[text])


def _table_to_markdown(table) -> str:
    rows: list[list[str]] = []
    for row in table.rows:
        cells = [" ".join(cell.text.split()) for cell in row.cells]
        rows.append(cells)
    if not rows:
        return ""
    header = rows[0]
    lines = [
        "| " + " | ".join(header) + " |",
        "| " + " | ".join("---" for _ in header) + " |",
    ]
    for row in rows[1:]:
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


def _load_pdf(path: Path, doc_id: str, openai_client=None) -> LoadedDocument:
    pdf = pymupdf.open(str(path))
    page_texts: list[str] = []
    used_ocr = False
    for page_index, page in enumerate(pdf):
        text = page.get_text("text").strip()
        tables_markdown = _extract_pdf_tables(page)
        if text:
            combined = text
            if tables_markdown:
                combined = f"{text}\n\n{tables_markdown}"
            page_texts.append(combined)
            continue

        ocr_text = _ocr_pdf_page(page, openai_client=openai_client)
        used_ocr = True
        if tables_markdown:
            ocr_text = f"{ocr_text}\n\n{tables_markdown}".strip()
        page_texts.append(ocr_text)
        logger.info("OCR used for %s page %s", doc_id, page_index + 1)

    text = "\n\n".join(part for part in page_texts if part.strip())
    return LoadedDocument(
        doc_id=doc_id,
        text=text,
        page_texts=page_texts,
        used_ocr=used_ocr,
    )


def _extract_pdf_tables(page) -> str:
    try:
        finder = page.find_tables()
    except Exception:
        return ""
    blocks: list[str] = []
    for table in finder.tables:
        rows = table.extract()
        if not rows:
            continue
        cleaned = [
            [" ".join(str(cell or "").split()) for cell in row]
            for row in rows
        ]
        header = cleaned[0]
        lines = [
            "| " + " | ".join(header) + " |",
            "| " + " | ".join("---" for _ in header) + " |",
        ]
        for row in cleaned[1:]:
            lines.append("| " + " | ".join(row) + " |")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def _ocr_pdf_page(page, openai_client=None) -> str:
    pymupdf_text = _ocr_with_pymupdf(page)
    if pymupdf_text.strip():
        return pymupdf_text

    pix = page.get_pixmap(dpi=200)
    image_bytes = pix.tobytes("png")

    tesseract_text = _ocr_with_tesseract(image_bytes)
    if tesseract_text.strip():
        return tesseract_text

    if openai_client is not None:
        vision_text = _ocr_with_openai(image_bytes, openai_client)
        if vision_text.strip():
            return vision_text

    logger.error("OCR produced no text for a scanned page")
    return ""


def _ocr_with_pymupdf(page) -> str:
    try:
        textpage = page.get_textpage_ocr(dpi=200, full=True)
        return page.get_text("text", textpage=textpage).strip()
    except Exception as exc:
        logger.warning("PyMuPDF OCR unavailable: %s", exc)
        return ""


def _ocr_with_tesseract(image_bytes: bytes) -> str:
    try:
        import io

        import pytesseract
        from PIL import Image

        image = Image.open(io.BytesIO(image_bytes))
        return pytesseract.image_to_string(image)
    except Exception as exc:
        logger.warning("Tesseract OCR unavailable: %s", exc)
        return ""


def _ocr_with_openai(image_bytes: bytes, client) -> str:
    import base64

    encoded = base64.b64encode(image_bytes).decode("ascii")
    response = client.chat.completions.create(
        model="gpt-4o-mini",
        temperature=0,
        messages=[
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": (
                            "Extract all readable text from this scanned HR document "
                            "image. Preserve headings and tables as markdown. "
                            "Return only the extracted text."
                        ),
                    },
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:image/png;base64,{encoded}",
                        },
                    },
                ],
            }
        ],
    )
    return response.choices[0].message.content or ""


def _normalize_whitespace(text: str) -> str:
    text = text.replace("\r\n", "\n")
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()
