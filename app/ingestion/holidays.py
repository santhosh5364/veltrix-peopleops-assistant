from __future__ import annotations

import re
from datetime import datetime

from app.ingestion.chunker import Chunk
from app.retrieval.eligibility import DocumentMeta

MONTH_PATTERN = (
    "January|February|March|April|May|June|July|August|"
    "September|October|November|December"
)

SPACED_DATE_RE = re.compile(
    rf"(?P<day>\d{{1,2}})\s+(?P<month>{MONTH_PATTERN})\s+(?P<year>\d{{4}})",
    re.IGNORECASE,
)
COMPACT_DATE_RE = re.compile(
    rf"(?P<day>\d{{1,2}})(?P<month>{MONTH_PATTERN})(?P<year>\d{{4}})",
    re.IGNORECASE,
)
WEEKDAYS = {
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
    "day",
    "holiday",
    "date",
    "restricted holiday",
}

METADATA_NAMES = {
    "applies to",
    "effective date",
    "document id",
    "version",
    "owner",
    "classification",
    "internal",
    "bengaluru, india",
    "austin, united states",
    "berlin, germany",
}


def _is_valid_holiday_name(name: str) -> bool:
    cleaned = " ".join(name.split()).strip()
    if not cleaned:
        return False
    lowered = cleaned.lower()
    if lowered in WEEKDAYS or lowered in METADATA_NAMES:
        return False
    if lowered.startswith("people team"):
        return False
    return True


def _to_iso(day: str, month: str, year: str) -> str:
    return datetime.strptime(
        f"{int(day)} {month.title()} {year}", "%d %B %Y"
    ).date().isoformat()


def _parse_date_token(token: str) -> tuple[str, str, str] | None:
    spaced = SPACED_DATE_RE.fullmatch(token.strip())
    if spaced:
        return spaced.group("day"), spaced.group("month"), spaced.group("year")
    compact = COMPACT_DATE_RE.fullmatch(token.strip())
    if compact:
        return compact.group("day"), compact.group("month"), compact.group("year")
    return None


def _public_holiday_section(text: str) -> str:
    lowered = text.lower()
    cut_at = len(text)
    for marker in ("restricted holidays", "optional holidays", "floating holidays"):
        index = lowered.find(marker)
        if index != -1:
            cut_at = min(cut_at, index)
    return text[:cut_at]


def extract_holidays_from_text(
    text: str,
    *,
    region: str,
    source_doc_id: str,
    default_year: int | None = None,
) -> list[tuple[str, str, str, str]]:
    del default_year
    text = _public_holiday_section(text)
    found: dict[str, tuple[str, str, str, str]] = {}

    for line in text.splitlines():
        if "|" not in line:
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) < 3:
            continue
        parsed = _parse_date_token(cells[0])
        if not parsed:
            continue
        name = " ".join(cells[-1].split()).strip()
        if not _is_valid_holiday_name(name):
            continue
        iso_date = _to_iso(*parsed)
        found[iso_date] = (region, iso_date, name, source_doc_id)

    lines = [line.strip() for line in text.splitlines()]
    for index, line in enumerate(lines):
        parsed = _parse_date_token(line)
        if not parsed:
            continue
        name = None
        for look_ahead in range(1, 4):
            if index + look_ahead >= len(lines):
                break
            candidate = lines[index + look_ahead]
            if not candidate or candidate.startswith("|"):
                continue
            if _parse_date_token(candidate):
                break
            if not _is_valid_holiday_name(candidate):
                continue
            name = candidate
            break
        if name and _is_valid_holiday_name(name):
            iso_date = _to_iso(*parsed)
            found[iso_date] = (region, iso_date, name, source_doc_id)

    return list(found.values())


def extract_holidays_from_documents(
    documents: list[DocumentMeta],
    chunks_by_doc: dict[str, list[Chunk]],
) -> list[tuple[str, str, str, str]]:
    holidays: list[tuple[str, str, str, str]] = []
    for document in documents:
        if document.doc_type != "calendar":
            continue
        regions = [region for region in document.regions if region != "GLOBAL"]
        if not regions:
            continue
        text = "\n".join(chunk.text for chunk in chunks_by_doc.get(document.doc_id, []))
        year = document.effective_date.year
        for region in regions:
            holidays.extend(
                extract_holidays_from_text(
                    text,
                    region=region,
                    source_doc_id=document.doc_id,
                    default_year=year,
                )
            )
    unique = {(item[0], item[1]): item for item in holidays}
    return list(unique.values())
