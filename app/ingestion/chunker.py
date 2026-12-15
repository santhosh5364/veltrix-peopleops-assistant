from __future__ import annotations

import re
from dataclasses import dataclass


HEADING_RE = re.compile(r"^(#{1,6}\s+.+|[A-Z][A-Za-z0-9 /&()\-]{2,80})$", re.MULTILINE)


@dataclass
class Chunk:
    doc_id: str
    chunk_id: str
    text: str
    locator: str
    page_number: int | None = None


def chunk_document(
    doc_id: str,
    text: str,
    page_texts: list[str] | None = None,
) -> list[Chunk]:
    if page_texts and len(page_texts) > 1:
        chunks: list[Chunk] = []
        for index, page_text in enumerate(page_texts, start=1):
            page_chunks = _chunk_single_text(
                doc_id=doc_id,
                text=page_text,
                default_locator=f"p. {index}",
                page_number=index,
                id_prefix=f"{doc_id}-p{index}",
            )
            chunks.extend(page_chunks)
        return chunks
    return _chunk_single_text(
        doc_id=doc_id,
        text=text,
        default_locator="p. 1",
        page_number=1,
        id_prefix=doc_id,
    )


def _chunk_single_text(
    *,
    doc_id: str,
    text: str,
    default_locator: str,
    page_number: int | None,
    id_prefix: str,
) -> list[Chunk]:
    cleaned = text.strip()
    if not cleaned:
        return []

    sections = _split_by_headings(cleaned)
    chunks: list[Chunk] = []
    counter = 0
    for locator, section_text in sections:
        for piece in _split_to_size(section_text, max_chars=1200):
            counter += 1
            chunks.append(
                Chunk(
                    doc_id=doc_id,
                    chunk_id=f"{id_prefix}-{counter}",
                    text=piece,
                    locator=locator or default_locator,
                    page_number=page_number,
                )
            )
    return chunks


def _split_by_headings(text: str) -> list[tuple[str, str]]:
    matches = list(HEADING_RE.finditer(text))
    if not matches:
        return [("", text)]

    sections: list[tuple[str, str]] = []
    if matches[0].start() > 0:
        preface = text[: matches[0].start()].strip()
        if preface:
            sections.append(("", preface))

    for index, match in enumerate(matches):
        start = match.start()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        heading = match.group(0).strip().lstrip("#").strip()
        body = text[start:end].strip()
        if body:
            sections.append((heading, body))
    return sections


def _split_to_size(text: str, max_chars: int) -> list[str]:
    if len(text) <= max_chars:
        return [text]
    paragraphs = [part.strip() for part in text.split("\n\n") if part.strip()]
    chunks: list[str] = []
    current: list[str] = []
    current_len = 0
    for paragraph in paragraphs:
        extra = len(paragraph) + (2 if current else 0)
        if current and current_len + extra > max_chars:
            chunks.append("\n\n".join(current))
            current = [paragraph]
            current_len = len(paragraph)
        else:
            current.append(paragraph)
            current_len += extra
    if current:
        chunks.append("\n\n".join(current))
    return chunks or [text[:max_chars]]