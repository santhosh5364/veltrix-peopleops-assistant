.PHONY: test run ingest

test:
	pytest -q

run:
	uvicorn app.main:app --host 0.0.0.0 --port 8000

ingest:
	python -c "from app.config import get_settings; from app.retrieval.store import VectorStore; from app.ingestion.pipeline import IngestionPipeline; s=get_settings(); p=IngestionPipeline(s, VectorStore(s.index_dir, s.embedding_model)); p.run()"
