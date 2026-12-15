from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

import faiss
import numpy as np


@dataclass
class StoredChunk:
    chunk_id: str
    doc_id: str
    text: str
    locator: str
    page_number: int | None
    doc_type: str
    regions: list[str]
    effective_date: str
    access_level: str
    title: str


class VectorStore:
    def __init__(self, index_dir: Path, embedding_model_name: str) -> None:
        self.index_dir = Path(index_dir)
        self.embedding_model_name = embedding_model_name
        self.chunks: list[StoredChunk] = []
        self.index: faiss.IndexFlatIP | None = None
        self._model = None

    @property
    def ready(self) -> bool:
        return self.index is not None and bool(self.chunks)

    def _load_model(self):
        if self._model is None:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(self.embedding_model_name)
        return self._model

    def build(self, chunks: list[StoredChunk]) -> None:
        self.chunks = chunks
        if not chunks:
            self.index = faiss.IndexFlatIP(384)
            return
        model = self._load_model()
        texts = [chunk.text for chunk in chunks]
        vectors = model.encode(
            texts,
            convert_to_numpy=True,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        vectors = np.asarray(vectors, dtype="float32")
        self.index = faiss.IndexFlatIP(vectors.shape[1])
        self.index.add(vectors)
        self.save()

    def save(self) -> None:
        self.index_dir.mkdir(parents=True, exist_ok=True)
        if self.index is not None:
            faiss.write_index(self.index, str(self.index_dir / "faiss.index"))
        payload = [asdict(chunk) for chunk in self.chunks]
        (self.index_dir / "chunks.json").write_text(
            json.dumps(payload),
            encoding="utf-8",
        )
        (self.index_dir / "meta.json").write_text(
            json.dumps({"embedding_model": self.embedding_model_name}),
            encoding="utf-8",
        )

    def load(self) -> bool:
        index_path = self.index_dir / "faiss.index"
        chunks_path = self.index_dir / "chunks.json"
        if not index_path.exists() or not chunks_path.exists():
            return False
        self.index = faiss.read_index(str(index_path))
        raw = json.loads(chunks_path.read_text(encoding="utf-8"))
        self.chunks = [StoredChunk(**item) for item in raw]
        return True

    def search(
        self,
        query: str,
        *,
        allowed_doc_ids: set[str],
        top_k: int = 12,
    ) -> list[StoredChunk]:
        if self.index is None or not self.chunks:
            return []
        model = self._load_model()
        vector = model.encode(
            [query],
            convert_to_numpy=True,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        vector = np.asarray(vector, dtype="float32")
        scores, indices = self.index.search(vector, min(len(self.chunks), top_k * 5))
        results: list[StoredChunk] = []
        for idx in indices[0]:
            if idx < 0:
                continue
            chunk = self.chunks[idx]
            if chunk.doc_id not in allowed_doc_ids:
                continue
            results.append(chunk)
            if len(results) >= top_k:
                break
        return results
