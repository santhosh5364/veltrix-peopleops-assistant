from datetime import date
from pathlib import Path
import json

from app.ingestion.chunker import chunk_document
from app.ingestion.holidays import extract_holidays_from_documents, extract_holidays_from_text
from app.ingestion.loaders import load_document
from app.retrieval.eligibility import DocumentMeta


def test_extract_us_table_holidays():
    loaded = load_document(
        Path("data/corpus/holiday_calendar_us_2026.html"), "CAL-HOL-US-2026"
    )
    holidays = extract_holidays_from_text(
        loaded.text, region="US", source_doc_id="CAL-HOL-US-2026"
    )
    dates = {item[1] for item in holidays}
    assert "2026-01-01" in dates
    assert "2026-07-03" in dates
    assert len(holidays) == 10


def test_extract_india_public_not_restricted():
    loaded = load_document(
        Path("data/corpus/holiday_calendar_india_2026.pdf"), "CAL-HOL-IN-2026"
    )
    holidays = extract_holidays_from_text(
        loaded.text, region="IN", source_doc_id="CAL-HOL-IN-2026"
    )
    names = {item[2].lower() for item in holidays}
    assert "republic day" in names
    assert "holi" not in names
    assert len(holidays) == 12


def test_calendar_documents_ingest_all_regions():
    manifest = json.loads(Path("data/manifest.json").read_text(encoding="utf-8"))
    documents = []
    chunks_by_doc = {}
    for item in manifest:
        if item["doc_type"] != "calendar":
            continue
        meta = DocumentMeta(
            doc_id=item["doc_id"],
            file=item["file"],
            title=item["title"],
            doc_type=item["doc_type"],
            regions=tuple(item["regions"]),
            effective_date=date.fromisoformat(item["effective_date"]),
            access_level=item["access_level"],
        )
        documents.append(meta)
        loaded = load_document(Path("data/corpus") / item["file"], item["doc_id"])
        chunks_by_doc[item["doc_id"]] = chunk_document(
            item["doc_id"], loaded.text, loaded.page_texts
        )
    holidays = extract_holidays_from_documents(documents, chunks_by_doc)
    regions = {item[0] for item in holidays}
    assert regions == {"IN", "US", "DE"}
