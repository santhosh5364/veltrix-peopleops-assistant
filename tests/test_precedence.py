from datetime import date

from app.retrieval.eligibility import (
    DocumentMeta,
    filter_eligible_documents,
    find_upcoming_documents,
    pick_winning_documents,
)


def _doc(
    doc_id: str,
    doc_type: str,
    regions: tuple[str, ...],
    effective: str,
    access: str = "all",
) -> DocumentMeta:
    return DocumentMeta(
        doc_id=doc_id,
        file=f"{doc_id}.pdf",
        title=doc_id,
        doc_type=doc_type,
        regions=regions,
        effective_date=date.fromisoformat(effective),
        access_level=access,
    )


def test_worked_example_india_employee():
    docs = [
        _doc("V1", "policy", ("GLOBAL",), "2025-01-01"),
        _doc("V2", "policy", ("GLOBAL",), "2026-04-01"),
        _doc("FAQ", "faq", ("GLOBAL",), "2025-06-01"),
        _doc("DE", "addendum", ("DE",), "2026-05-01"),
        _doc("V3", "policy", ("GLOBAL",), "2027-01-01"),
    ]
    eligible = filter_eligible_documents(
        docs, role="employee", region="IN", reference_date=date(2026, 9, 15)
    )
    winners = pick_winning_documents(eligible)
    assert [doc.doc_id for doc in winners] == ["V2"]
    upcoming = find_upcoming_documents(
        docs, role="employee", region="IN", reference_date=date(2026, 9, 15)
    )
    assert [doc.doc_id for doc in upcoming] == ["V3"]


def test_worked_example_germany_employee():
    docs = [
        _doc("V1", "policy", ("GLOBAL",), "2025-01-01"),
        _doc("V2", "policy", ("GLOBAL",), "2026-04-01"),
        _doc("FAQ", "faq", ("GLOBAL",), "2025-06-01"),
        _doc("DE", "addendum", ("DE",), "2026-05-01"),
        _doc("V3", "policy", ("GLOBAL",), "2027-01-01"),
    ]
    eligible = filter_eligible_documents(
        docs, role="employee", region="DE", reference_date=date(2026, 9, 15)
    )
    winners = pick_winning_documents(eligible)
    assert [doc.doc_id for doc in winners] == ["DE"]
    upcoming = find_upcoming_documents(
        docs, role="employee", region="DE", reference_date=date(2026, 9, 15)
    )
    assert upcoming == []


def test_historical_reference_date():
    docs = [
        _doc("V1", "policy", ("GLOBAL",), "2025-01-01"),
        _doc("V2", "policy", ("GLOBAL",), "2026-04-01"),
    ]
    eligible = filter_eligible_documents(
        docs, role="employee", region="IN", reference_date=date(2025, 8, 1)
    )
    winners = pick_winning_documents(eligible)
    assert [doc.doc_id for doc in winners] == ["V1"]


def test_faq_loses_to_policy_on_authority():
    docs = [
        _doc("POL", "policy", ("GLOBAL",), "2025-01-01"),
        _doc("FAQ", "faq", ("GLOBAL",), "2026-05-01"),
    ]
    winners = pick_winning_documents(docs)
    assert [doc.doc_id for doc in winners] == ["POL"]
