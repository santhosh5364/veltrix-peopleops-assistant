from datetime import date
from pathlib import Path
import shutil
import tempfile

from app.data_access.db import get_connection, init_extra_tables
from app.data_access.employees import get_employee
from app.retrieval.eligibility import DocumentMeta, can_access_document, filter_eligible_documents
from app.tools.leave_tools import LeaveTools, REFUSAL_MESSAGE


def _seed_db(path: Path) -> None:
    source = Path("data/veltrix.db")
    shutil.copy(source, path)


def test_document_access_by_role():
    assert can_access_document("employee", "all")
    assert not can_access_document("employee", "managers")
    assert not can_access_document("employee", "hr")
    assert can_access_document("manager", "managers")
    assert not can_access_document("manager", "hr")
    assert can_access_document("hr", "hr")


def test_restricted_documents_filtered_before_retrieval():
    docs = [
        DocumentMeta(
            doc_id="ALL",
            file="a.pdf",
            title="All",
            doc_type="policy",
            regions=("GLOBAL",),
            effective_date=date(2025, 1, 1),
            access_level="all",
        ),
        DocumentMeta(
            doc_id="MGR",
            file="b.pdf",
            title="Managers",
            doc_type="handbook",
            regions=("GLOBAL",),
            effective_date=date(2025, 1, 1),
            access_level="managers",
        ),
        DocumentMeta(
            doc_id="HR",
            file="c.pdf",
            title="HR",
            doc_type="policy",
            regions=("GLOBAL",),
            effective_date=date(2025, 1, 1),
            access_level="hr",
        ),
    ]
    employee_docs = filter_eligible_documents(
        docs, role="employee", region="IN", reference_date=date(2026, 9, 15)
    )
    assert [doc.doc_id for doc in employee_docs] == ["ALL"]


def test_leave_access_employee_cannot_view_peer():
    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "veltrix.db"
        _seed_db(db_path)
        connection = get_connection(db_path)
        init_extra_tables(connection)
        requester = get_employee(connection, "E2004")
        assert requester is not None
        tools = LeaveTools(connection, requester, date(2026, 9, 15))
        result = tools.get_leave_balance("E2005")
        assert result.status == "error"
        assert result.error == REFUSAL_MESSAGE
        connection.close()


def test_manager_can_view_direct_report_only():
    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "veltrix.db"
        _seed_db(db_path)
        connection = get_connection(db_path)
        requester = get_employee(connection, "E2002")
        assert requester is not None
        tools = LeaveTools(connection, requester, date(2026, 9, 15))
        ok = tools.get_leave_balance("E2004")
        denied = tools.get_leave_balance("E2008")
        assert ok.status == "success"
        assert denied.status == "error"
        assert denied.error == REFUSAL_MESSAGE
        connection.close()


def test_hr_can_view_any_one_employee():
    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "veltrix.db"
        _seed_db(db_path)
        connection = get_connection(db_path)
        requester = get_employee(connection, "E1001")
        assert requester is not None
        tools = LeaveTools(connection, requester, date(2026, 9, 15))
        result = tools.get_leave_balance("E4004")
        assert result.status == "success"
        connection.close()


def test_non_manager_cannot_use_get_team_leave():
    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "veltrix.db"
        _seed_db(db_path)
        connection = get_connection(db_path)
        requester = get_employee(connection, "E2004")
        assert requester is not None
        tools = LeaveTools(connection, requester, date(2026, 9, 15))
        result = tools.get_team_leave("2026-10-01", "2026-10-31")
        assert result.status == "error"
        connection.close()
