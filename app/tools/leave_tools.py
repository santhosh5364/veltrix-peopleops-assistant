from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone

import sqlite3

from app.data_access.employees import EmployeeRecord, get_employee, list_direct_reports
from app.data_access.leave import LeaveRepository
from app.privacy.masking import mask_email
from app.tools.working_days import count_working_days

REFUSAL_MESSAGE = "I can't share information about that employee."


@dataclass
class ToolResult:
    name: str
    args: dict
    status: str
    data: dict | list | str | None = None
    error: str | None = None


class LeaveTools:
    def __init__(
        self,
        connection: sqlite3.Connection,
        requester: EmployeeRecord,
        today: date,
        eligible_holiday_doc_ids: set[str] | None = None,
    ) -> None:
        self.connection = connection
        self.requester = requester
        self.today = today
        self.eligible_holiday_doc_ids = eligible_holiday_doc_ids
        self.repo = LeaveRepository(connection)

    def get_holidays(
        self, region: str, eligible_doc_ids: set[str] | None = None
    ) -> set[date]:
        if eligible_doc_ids:
            placeholders = ",".join("?" for _ in eligible_doc_ids)
            rows = self.connection.execute(
                f"""
                SELECT holiday_date
                FROM holidays
                WHERE region = ?
                  AND source_doc_id IN ({placeholders})
                """,
                (region, *eligible_doc_ids),
            ).fetchall()
        else:
            rows = self.connection.execute(
                "SELECT holiday_date FROM holidays WHERE region = ?",
                (region,),
            ).fetchall()
        return {date.fromisoformat(row["holiday_date"]) for row in rows}

    def can_view_employee(self, target_employee_id: str) -> bool:
        if target_employee_id == self.requester.employee_id:
            return True
        if self.requester.role == "hr":
            return get_employee(self.connection, target_employee_id) is not None
        if self.requester.role == "manager":
            reports = {
                employee.employee_id
                for employee in list_direct_reports(
                    self.connection, self.requester.employee_id
                )
            }
            return target_employee_id in reports
        return False

    def get_leave_balance(
        self, employee_id: str, leave_type: str | None = None
    ) -> ToolResult:
        args = {"employee_id": employee_id}
        if leave_type is not None:
            args["leave_type"] = leave_type
        if not self.can_view_employee(employee_id):
            return ToolResult(
                name="get_leave_balance",
                args=args,
                status="error",
                error=REFUSAL_MESSAGE,
            )
        balances = self.repo.get_balances(employee_id, leave_type)
        return ToolResult(
            name="get_leave_balance",
            args=args,
            status="success",
            data=[
                {
                    "employee_id": item.employee_id,
                    "leave_type": item.leave_type,
                    "balance_days": item.balance_days,
                }
                for item in balances
            ],
        )

    def list_leave_requests(
        self, employee_id: str, status: str | None = None
    ) -> ToolResult:
        args = {"employee_id": employee_id}
        if status is not None:
            args["status"] = status
        if not self.can_view_employee(employee_id):
            return ToolResult(
                name="list_leave_requests",
                args=args,
                status="error",
                error=REFUSAL_MESSAGE,
            )
        requests = self.repo.list_requests(employee_id, status)
        return ToolResult(
            name="list_leave_requests",
            args=args,
            status="success",
            data=[
                {
                    "request_id": item.request_id,
                    "employee_id": item.employee_id,
                    "leave_type": item.leave_type,
                    "start_date": item.start_date,
                    "end_date": item.end_date,
                    "working_days": item.working_days,
                    "status": item.status,
                    "created_at": item.created_at,
                }
                for item in requests
            ],
        )

    def get_team_leave(self, start_date: str, end_date: str) -> ToolResult:
        args = {"start_date": start_date, "end_date": end_date}
        if self.requester.role != "manager":
            return ToolResult(
                name="get_team_leave",
                args=args,
                status="error",
                error="Only managers can view team leave.",
            )
        requests = self.repo.list_team_leave(
            self.requester.employee_id, start_date, end_date
        )
        reports = {
            employee.employee_id: employee
            for employee in list_direct_reports(
                self.connection, self.requester.employee_id
            )
        }
        payload = []
        for item in requests:
            employee = reports.get(item.employee_id)
            payload.append(
                {
                    "request_id": item.request_id,
                    "employee_id": item.employee_id,
                    "full_name": employee.full_name if employee else None,
                    "email": mask_email(employee.email) if employee else None,
                    "leave_type": item.leave_type,
                    "start_date": item.start_date,
                    "end_date": item.end_date,
                    "working_days": item.working_days,
                    "status": item.status,
                }
            )
        return ToolResult(
            name="get_team_leave",
            args=args,
            status="success",
            data=payload,
        )

    def validate_apply_leave(
        self, leave_type: str, start_date: str, end_date: str
    ) -> ToolResult:
        args = {
            "leave_type": leave_type,
            "start_date": start_date,
            "end_date": end_date,
        }
        try:
            working_days = self._validate_apply_rules(leave_type, start_date, end_date)
        except ValueError as exc:
            return ToolResult(
                name="apply_leave",
                args=args,
                status="error",
                error=str(exc),
            )
        return ToolResult(
            name="apply_leave",
            args=args,
            status="pending_confirmation",
            data={
                "leave_type": leave_type,
                "start_date": start_date,
                "end_date": end_date,
                "working_days": working_days,
                "employee_id": self.requester.employee_id,
            },
        )

    def apply_leave(
        self, leave_type: str, start_date: str, end_date: str
    ) -> ToolResult:
        args = {
            "leave_type": leave_type,
            "start_date": start_date,
            "end_date": end_date,
        }
        try:
            working_days = self._validate_apply_rules(leave_type, start_date, end_date)
            created = self.repo.apply_leave(
                employee_id=self.requester.employee_id,
                leave_type=leave_type,
                start_date=start_date,
                end_date=end_date,
                working_days=working_days,
                created_at=datetime.now(timezone.utc)
                .replace(tzinfo=None)
                .isoformat(timespec="seconds"),
            )
        except ValueError as exc:
            return ToolResult(
                name="apply_leave",
                args=args,
                status="error",
                error=str(exc),
            )
        return ToolResult(
            name="apply_leave",
            args=args,
            status="success",
            data={
                "request_id": created.request_id,
                "leave_type": created.leave_type,
                "start_date": created.start_date,
                "end_date": created.end_date,
                "working_days": created.working_days,
                "status": created.status,
            },
        )

    def validate_cancel_leave(self, request_id: str) -> ToolResult:
        args = {"request_id": request_id}
        try:
            request = self._validate_cancel_rules(request_id)
        except ValueError as exc:
            return ToolResult(
                name="cancel_leave",
                args=args,
                status="error",
                error=str(exc),
            )
        return ToolResult(
            name="cancel_leave",
            args=args,
            status="pending_confirmation",
            data={
                "request_id": request.request_id,
                "leave_type": request.leave_type,
                "start_date": request.start_date,
                "end_date": request.end_date,
                "working_days": request.working_days,
                "status": request.status,
            },
        )

    def cancel_leave(self, request_id: str) -> ToolResult:
        args = {"request_id": request_id}
        try:
            self._validate_cancel_rules(request_id)
            cancelled = self.repo.cancel_leave(request_id, self.today)
        except ValueError as exc:
            return ToolResult(
                name="cancel_leave",
                args=args,
                status="error",
                error=str(exc),
            )
        return ToolResult(
            name="cancel_leave",
            args=args,
            status="success",
            data={
                "request_id": cancelled.request_id,
                "status": cancelled.status,
                "working_days_restored": cancelled.working_days,
            },
        )

    def _validate_apply_rules(
        self, leave_type: str, start_date: str, end_date: str
    ) -> int:
        if leave_type not in {"annual", "sick"}:
            raise ValueError("leave_type must be 'annual' or 'sick'")
        start = date.fromisoformat(start_date)
        end = date.fromisoformat(end_date)
        if start.year != 2026 or end.year != 2026:
            raise ValueError("Leave must be within the 2026 calendar year")
        if start < self.today:
            raise ValueError("start_date must be on or after today")
        if end < start:
            raise ValueError("end_date must be on or after start_date")

        holidays = self.get_holidays(
            self.requester.region, self.eligible_holiday_doc_ids
        )
        working_days = count_working_days(start, end, holidays)
        if working_days == 0:
            raise ValueError("Request has zero working days")

        balances = self.repo.get_balances(self.requester.employee_id, leave_type)
        if not balances:
            raise ValueError(f"No {leave_type} balance found")
        if working_days > balances[0].balance_days:
            raise ValueError(
                f"Insufficient {leave_type} balance: need {working_days}, "
                f"have {balances[0].balance_days}"
            )

        overlaps = self.repo.overlapping_active_requests(
            self.requester.employee_id, start_date, end_date
        )
        if overlaps:
            raise ValueError(
                "Request overlaps an existing pending or approved leave request"
            )
        return working_days

    def _validate_cancel_rules(self, request_id: str):
        request = self.repo.get_request(request_id)
        if request is None or request.employee_id != self.requester.employee_id:
            raise ValueError("Leave request not found")
        if request.status not in {"pending", "approved"}:
            raise ValueError("Only pending or approved requests can be cancelled")
        if date.fromisoformat(request.start_date) <= self.today:
            raise ValueError("Only future leave requests can be cancelled")
        return request
