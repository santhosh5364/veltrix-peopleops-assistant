from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from openai import OpenAI

from app.config import Settings
from app.data_access.db import get_connection, init_extra_tables
from app.ingestion.chunker import Chunk, chunk_document
from app.ingestion.holidays import extract_holidays_from_documents
from app.ingestion.loaders import load_document
from app.privacy.logging_utils import get_logger
from app.retrieval.eligibility import DocumentMeta
from app.retrieval.store import StoredChunk, VectorStore

logger = get_logger(__name__)


@dataclass
class IngestionState:
    ready: bool = False
    error: str | None = None
    documents: list[DocumentMeta] | None = None
    chunks_by_doc: dict[str, list[Chunk]] | None = None


class IngestionPipeline:
    def __init__(self, settings: Settings, vector_store: VectorStore) -> None:
        self.settings = settings
        self.vector_store = vector_store
        self.state = IngestionState()
        self._lock = threading.Lock()

    def run(self) -> None:
        with self._lock:
            try:
                self._ingest()
                self.state.ready = True
                self.state.error = None
                logger.info("Ingestion completed successfully")
            except Exception as exc:
                self.state.ready = False
                self.state.error = str(exc)
                logger.exception("Ingestion failed: %s", exc)
                raise

    def _ingest(self) -> None:
        manifest = json.loads(self.settings.manifest_path.read_text(encoding="utf-8"))
        documents = [
            DocumentMeta(
                doc_id=item["doc_id"],
                file=item["file"],
                title=item["title"],
                doc_type=item["doc_type"],
                regions=tuple(item["regions"]),
                effective_date=date.fromisoformat(item["effective_date"]),
                access_level=item["access_level"],
            )
            for item in manifest
        ]

        openai_client = None
        if self.settings.openai_api_key:
            openai_client = OpenAI(api_key=self.settings.openai_api_key)

        chunks_by_doc: dict[str, list[Chunk]] = {}
        stored_chunks: list[StoredChunk] = []

        for document in documents:
            path = self.settings.corpus_dir / document.file
            if not path.exists():
                raise FileNotFoundError(f"Missing corpus file: {path}")
            loaded = load_document(path, document.doc_id, openai_client=openai_client)
            chunks = chunk_document(
                doc_id=document.doc_id,
                text=loaded.text,
                page_texts=loaded.page_texts,
            )
            chunks_by_doc[document.doc_id] = chunks
            for chunk in chunks:
                stored_chunks.append(
                    StoredChunk(
                        chunk_id=chunk.chunk_id,
                        doc_id=chunk.doc_id,
                        text=chunk.text,
                        locator=chunk.locator,
                        page_number=chunk.page_number,
                        doc_type=document.doc_type,
                        regions=list(document.regions),
                        effective_date=document.effective_date.isoformat(),
                        access_level=document.access_level,
                        title=document.title,
                    )
                )
            logger.info(
                "Ingested %s (%s chunks, ocr=%s)",
                document.doc_id,
                len(chunks),
                loaded.used_ocr,
            )

        self.vector_store.build(stored_chunks)
        self._persist_holidays(documents, chunks_by_doc)
        self.state.documents = documents
        self.state.chunks_by_doc = chunks_by_doc

        meta_path = Path(self.settings.index_dir) / "documents.json"
        meta_path.parent.mkdir(parents=True, exist_ok=True)
        meta_path.write_text(
            json.dumps(
                [
                    {
                        "doc_id": doc.doc_id,
                        "file": doc.file,
                        "title": doc.title,
                        "doc_type": doc.doc_type,
                        "regions": list(doc.regions),
                        "effective_date": doc.effective_date.isoformat(),
                        "access_level": doc.access_level,
                    }
                    for doc in documents
                ]
            ),
            encoding="utf-8",
        )

    def _persist_holidays(
        self,
        documents: list[DocumentMeta],
        chunks_by_doc: dict[str, list[Chunk]],
    ) -> None:
        holidays = extract_holidays_from_documents(documents, chunks_by_doc)
        connection = get_connection(self.settings.db_path)
        try:
            init_extra_tables(connection)
            connection.execute("DELETE FROM holidays")
            connection.executemany(
                """
                INSERT INTO holidays (region, holiday_date, name, source_doc_id)
                VALUES (?, ?, ?, ?)
                """,
                holidays,
            )
            connection.execute(
                """
                INSERT INTO ingestion_meta(key, value)
                VALUES('holidays_count', ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (str(len(holidays)),),
            )
            connection.commit()
            logger.info("Stored %s holiday rows", len(holidays))
        finally:
            connection.close()
