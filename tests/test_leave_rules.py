from datetime import date
from pathlib import Path
import shutil
import tempfile

from app.data_access.db import get_connection, init_extra_tables
from app.data_access.employees import get_employee
from app.tools.leave_tools import LeaveTools


def _prepare_db() -> tuple:
    tmp = tempfile.TemporaryDirectory()
    db_path = Path(tmp.name) / "veltrix.db"
    shutil.copy(Path("data/veltrix.db"), db_path)
    connection = get_connection(db_path)
    init_extra_tables(connection)
    connection.execute("DELETE FROM holidays")
    connection.execute(
        "INSERT INTO holidays(region, holiday_date, name, source_doc_id) VALUES (?, ?, ?, ?)",
        ("IN", "2026-10-02", "Gandhi Jayanti", "CAL-HOL-IN-2026"),
    )
    connection.commit()
    return tmp, connection


def test_apply_leave_rejects_past_start():
    tmp, connection = _prepare_db()
    try:
        requester = get_employee(connection, "E2004")
        tools = LeaveTools(connection, requester, date(2026, 9, 15))
        result = tools.validate_apply_leave("annual", "2026-09-01", "2026-09-03")
        assert result.status == "error"
        assert "on or after today" in (result.error or "")
    finally:
        connection.close()
        tmp.cleanup()


def test_apply_leave_rejects_zero_working_days():
    tmp, connection = _prepare_db()
    try:
        requester = get_employee(connection, "E2004")
        tools = LeaveTools(connection, requester, date(2026, 9, 15))
        result = tools.validate_apply_leave("annual", "2026-10-03", "2026-10-04")
        assert result.status == "error"
        assert "zero working days" in (result.error or "").lower()
    finally:
        connection.close()
        tmp.cleanup()


def test_apply_leave_rejects_overlap():
    tmp, connection = _prepare_db()
    try:
        requester = get_employee(connection, "E2004")
        tools = LeaveTools(connection, requester, date(2026, 9, 15))
        result = tools.validate_apply_leave("annual", "2026-11-10", "2026-11-12")
        assert result.status == "error"
        assert "overlaps" in (result.error or "").lower()
    finally:
        connection.close()
        tmp.cleanup()


def test_apply_leave_proposal_and_execute():
    tmp, connection = _prepare_db()
    try:
        requester = get_employee(connection, "E2004")
        tools = LeaveTools(connection, requester, date(2026, 9, 15))
        proposal = tools.validate_apply_leave("annual", "2026-09-21", "2026-09-22")
        assert proposal.status == "pending_confirmation"
        assert proposal.data["working_days"] == 2

        before = tools.get_leave_balance("E2004", "annual").data[0]["balance_days"]
        applied = tools.apply_leave("annual", "2026-09-21", "2026-09-22")
        assert applied.status == "success"
        after = tools.get_leave_balance("E2004", "annual").data[0]["balance_days"]
        assert after == before - 2
    finally:
        connection.close()
        tmp.cleanup()


def test_cancel_leave_future_only():
    tmp, connection = _prepare_db()
    try:
        requester = get_employee(connection, "E2004")
        tools = LeaveTools(connection, requester, date(2026, 9, 15))
        applied = tools.apply_leave("annual", "2026-09-28", "2026-09-29")
        assert applied.status == "success"
        request_id = applied.data["request_id"]

        proposal = tools.validate_cancel_leave(request_id)
        assert proposal.status == "pending_confirmation"
        cancelled = tools.cancel_leave(request_id)
        assert cancelled.status == "success"
    finally:
        connection.close()
        tmp.cleanup()


def test_cancel_rejects_started_leave():
    tmp, connection = _prepare_db()
    try:
        requester = get_employee(connection, "E2004")
        tools = LeaveTools(connection, requester, date(2026, 5, 10))
        result = tools.validate_cancel_leave("6ce9da66-1dcf-484c-9e02-79e17f9ac098")
        assert result.status == "error"
    finally:
        connection.close()
        tmp.cleanup()
