from __future__ import annotations

import tiktoken

from app.retrieval.store import StoredChunk

_ENCODING = None


def get_encoding():
    global _ENCODING
    if _ENCODING is None:
        _ENCODING = tiktoken.get_encoding("cl100k_base")
    return _ENCODING


def count_tokens(text: str) -> int:
    return len(get_encoding().encode(text))


def pack_chunks(
    chunks: list[StoredChunk],
    max_tokens: int,
) -> tuple[list[StoredChunk], int]:
    selected: list[StoredChunk] = []
    total = 0
    for chunk in chunks:
        chunk_tokens = count_tokens(chunk.text)
        if selected and total + chunk_tokens > max_tokens:
            break
        if not selected and chunk_tokens > max_tokens:
            truncated = _truncate_to_tokens(chunk.text, max_tokens)
            selected.append(
                StoredChunk(
                    chunk_id=chunk.chunk_id,
                    doc_id=chunk.doc_id,
                    text=truncated,
                    locator=chunk.locator,
                    page_number=chunk.page_number,
                    doc_type=chunk.doc_type,
                    regions=chunk.regions,
                    effective_date=chunk.effective_date,
                    access_level=chunk.access_level,
                    title=chunk.title,
                )
            )
            return selected, count_tokens(truncated)
        selected.append(chunk)
        total += chunk_tokens
    return selected, total


def _truncate_to_tokens(text: str, max_tokens: int) -> str:
    encoding = get_encoding()
    tokens = encoding.encode(text)[:max_tokens]
    return encoding.decode(tokens)