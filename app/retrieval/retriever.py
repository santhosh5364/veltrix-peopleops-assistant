from __future__ import annotations

from datetime import date

from app.retrieval.eligibility import (
    DocumentMeta,
    filter_eligible_documents,
    find_upcoming_documents,
    pick_winning_documents,
)
from app.retrieval.store import StoredChunk, VectorStore
from app.retrieval.tokens import pack_chunks


class Retriever:
    def __init__(
        self,
        vector_store: VectorStore,
        documents: list[DocumentMeta],
        max_corpus_tokens: int = 3000,
    ) -> None:
        self.vector_store = vector_store
        self.documents = documents
        self.max_corpus_tokens = max_corpus_tokens
        self._docs_by_id = {doc.doc_id: doc for doc in documents}

    def eligible_documents(
        self,
        *,
        role: str,
        region: str,
        reference_date: date,
    ) -> list[DocumentMeta]:
        return filter_eligible_documents(
            self.documents,
            role=role,
            region=region,
            reference_date=reference_date,
        )

    def retrieve(
        self,
        query: str,
        *,
        role: str,
        region: str,
        reference_date: date,
        top_k: int = 10,
    ) -> tuple[list[StoredChunk], int, list[DocumentMeta], list[DocumentMeta]]:
        eligible = self.eligible_documents(
            role=role,
            region=region,
            reference_date=reference_date,
        )
        allowed_ids = {doc.doc_id for doc in eligible}
        hits = self.vector_store.search(
            query,
            allowed_doc_ids=allowed_ids,
            top_k=top_k,
        )
        packed, token_count = pack_chunks(hits, self.max_corpus_tokens)

        hit_docs = []
        seen = set()
        for chunk in packed:
            if chunk.doc_id in seen:
                continue
            seen.add(chunk.doc_id)
            meta = self._docs_by_id.get(chunk.doc_id)
            if meta:
                hit_docs.append(meta)

        winners = pick_winning_documents(hit_docs) if hit_docs else []
        upcoming = find_upcoming_documents(
            self.documents,
            role=role,
            region=region,
            reference_date=reference_date,
            current_winners=winners or eligible[:1],
        )
        return packed, token_count, winners, upcoming
