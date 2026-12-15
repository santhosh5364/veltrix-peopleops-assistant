from app.retrieval.store import StoredChunk
from app.retrieval.tokens import count_tokens, pack_chunks


def _chunk(text: str, doc_id: str = "DOC") -> StoredChunk:
    return StoredChunk(
        chunk_id="1",
        doc_id=doc_id,
        text=text,
        locator="p. 1",
        page_number=1,
        doc_type="policy",
        regions=["GLOBAL"],
        effective_date="2026-01-01",
        access_level="all",
        title="Doc",
    )


def test_pack_chunks_respects_budget():
    chunks = [_chunk("leave policy " * 200, "A"), _chunk("more text " * 200, "B")]
    packed, total = pack_chunks(chunks, max_tokens=50)
    assert total <= 50
    assert packed
    assert count_tokens("".join(chunk.text for chunk in packed)) <= 50
