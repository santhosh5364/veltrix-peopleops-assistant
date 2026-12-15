from __future__ import annotations

from dataclasses import dataclass
from datetime import date


AUTHORITY_RANK = {
    "policy": 0,
    "addendum": 0,
    "memo": 0,
    "handbook": 0,
    "calendar": 0,
    "faq": 1,
    "wiki": 1,
}

ROLE_ACCESS = {
    "employee": {"all"},
    "manager": {"all", "managers"},
    "hr": {"all", "managers", "hr"},
}


@dataclass(frozen=True)
class DocumentMeta:
    doc_id: str
    file: str
    title: str
    doc_type: str
    regions: tuple[str, ...]
    effective_date: date
    access_level: str


def can_access_document(role: str, access_level: str) -> bool:
    allowed = ROLE_ACCESS.get(role, set())
    return access_level in allowed


def is_region_match(doc_regions: tuple[str, ...] | list[str], employee_region: str) -> bool:
    return "GLOBAL" in doc_regions or employee_region in doc_regions


def filter_eligible_documents(
    documents: list[DocumentMeta],
    *,
    role: str,
    region: str,
    reference_date: date,
) -> list[DocumentMeta]:
    eligible: list[DocumentMeta] = []
    for document in documents:
        if not can_access_document(role, document.access_level):
            continue
        if not is_region_match(document.regions, region):
            continue
        if document.effective_date > reference_date:
            continue
        eligible.append(document)
    return eligible


def rank_document_precedence(document: DocumentMeta) -> tuple[int, int, date]:
    authority = AUTHORITY_RANK.get(document.doc_type, 99)
    scope = 0 if "GLOBAL" not in document.regions else 1
    return (authority, scope, document.effective_date)


def compare_precedence(left: DocumentMeta, right: DocumentMeta) -> int:
    left_rank = rank_document_precedence(left)
    right_rank = rank_document_precedence(right)
    if left_rank[0] != right_rank[0]:
        return -1 if left_rank[0] < right_rank[0] else 1
    if left_rank[1] != right_rank[1]:
        return -1 if left_rank[1] < right_rank[1] else 1
    if left_rank[2] != right_rank[2]:
        return -1 if left_rank[2] > right_rank[2] else 1
    return 0


def pick_winning_documents(documents: list[DocumentMeta]) -> list[DocumentMeta]:
    if not documents:
        return []
    best = documents[0]
    winners = [best]
    for document in documents[1:]:
        comparison = compare_precedence(document, best)
        if comparison < 0:
            best = document
            winners = [document]
        elif comparison == 0:
            winners.append(document)
    unique: dict[str, DocumentMeta] = {doc.doc_id: doc for doc in winners}
    return list(unique.values())


def find_upcoming_documents(
    documents: list[DocumentMeta],
    *,
    role: str,
    region: str,
    reference_date: date,
    current_winners: list[DocumentMeta] | None = None,
) -> list[DocumentMeta]:
    del current_winners
    candidates = [
        document
        for document in documents
        if document.effective_date > reference_date
        and can_access_document(role, document.access_level)
        and is_region_match(document.regions, region)
    ]
    upcoming: list[DocumentMeta] = []
    for candidate in candidates:
        eligible_on_date = filter_eligible_documents(
            documents,
            role=role,
            region=region,
            reference_date=candidate.effective_date,
        )
        winners = pick_winning_documents(eligible_on_date)
        if any(winner.doc_id == candidate.doc_id for winner in winners):
            upcoming.append(candidate)
    unique = {doc.doc_id: doc for doc in upcoming}
    return sorted(unique.values(), key=lambda item: item.effective_date)
