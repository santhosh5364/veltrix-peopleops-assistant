from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date

import sqlite3


@dataclass(frozen=True)
class LeaveBalance:
    employee_id: str
    leave_type: str
    balance_days: float


@dataclass(frozen=True)
class LeaveRequest:
    request_id: str
    employee_id: str
    leave_type: str
    start_date: str
    end_date: str
    working_days: int
    status: str
    created_at: str


class LeaveRepository:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection

    def get_balances(
        self, employee_id: str, leave_type: str | None = None
    ) -> list[LeaveBalance]:
        if leave_type:
            rows = self.connection.execute(
                """
                SELECT employee_id, leave_type, balance_days
                FROM leave_balances
                WHERE employee_id = ? AND leave_type = ?
                """,
                (employee_id, leave_type),
            ).fetchall()
        else:
            rows = self.connection.execute(
                """
                SELECT employee_id, leave_type, balance_days
                FROM leave_balances
                WHERE employee_id = ?
                ORDER BY leave_type
                """,
                (employee_id,),
            ).fetchall()
        return [
            LeaveBalance(
                employee_id=row["employee_id"],
                leave_type=row["leave_type"],
                balance_days=float(row["balance_days"]),
            )
            for row in rows
        ]

    def list_requests(
        self, employee_id: str, status: str | None = None
    ) -> list[LeaveRequest]:
        if status:
            rows = self.connection.execute(
                """
                SELECT *
                FROM leave_requests
                WHERE employee_id = ? AND status = ?
                ORDER BY start_date
                """,
                (employee_id, status),
            ).fetchall()
        else:
            rows = self.connection.execute(
                """
                SELECT *
                FROM leave_requests
                WHERE employee_id = ?
                ORDER BY start_date
                """,
                (employee_id,),
            ).fetchall()
        return [self._row_to_request(row) for row in rows]

    def get_request(self, request_id: str) -> LeaveRequest | None:
        row = self.connection.execute(
            "SELECT * FROM leave_requests WHERE request_id = ?",
            (request_id,),
        ).fetchone()
        if row is None:
            return None
        return self._row_to_request(row)

    def list_team_leave(
        self,
        manager_id: str,
        start_date: str,
        end_date: str,
    ) -> list[LeaveRequest]:
        rows = self.connection.execute(
            """
            SELECT lr.*
            FROM leave_requests lr
            JOIN employees e ON e.employee_id = lr.employee_id
            WHERE e.manager_id = ?
              AND lr.status IN ('pending', 'approved')
              AND lr.start_date <= ?
              AND lr.end_date >= ?
            ORDER BY lr.start_date, lr.employee_id
            """,
            (manager_id, end_date, start_date),
        ).fetchall()
        return [self._row_to_request(row) for row in rows]

    def overlapping_active_requests(
        self, employee_id: str, start_date: str, end_date: str
    ) -> list[LeaveRequest]:
        rows = self.connection.execute(
            """
            SELECT *
            FROM leave_requests
            WHERE employee_id = ?
              AND status IN ('pending', 'approved')
              AND start_date <= ?
              AND end_date >= ?
            """,
            (employee_id, end_date, start_date),
        ).fetchall()
        return [self._row_to_request(row) for row in rows]

    def apply_leave(
        self,
        employee_id: str,
        leave_type: str,
        start_date: str,
        end_date: str,
        working_days: int,
        created_at: str,
    ) -> LeaveRequest:
        request_id = str(uuid.uuid4())
        try:
            self.connection.execute("BEGIN")
            balance_row = self.connection.execute(
                """
                SELECT balance_days
                FROM leave_balances
                WHERE employee_id = ? AND leave_type = ?
                """,
                (employee_id, leave_type),
            ).fetchone()
            if balance_row is None:
                raise ValueError(f"No {leave_type} balance found for {employee_id}")
            current_balance = float(balance_row["balance_days"])
            if working_days > current_balance:
                raise ValueError("Insufficient leave balance")

            self.connection.execute(
                """
                INSERT INTO leave_requests (
                    request_id, employee_id, leave_type, start_date, end_date,
                    working_days, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'pending', ?)
                """,
                (
                    request_id,
                    employee_id,
                    leave_type,
                    start_date,
                    end_date,
                    working_days,
                    created_at,
                ),
            )
            self.connection.execute(
                """
                UPDATE leave_balances
                SET balance_days = balance_days - ?
                WHERE employee_id = ? AND leave_type = ?
                """,
                (working_days, employee_id, leave_type),
            )
            self.connection.commit()
        except Exception:
            self.connection.rollback()
            raise

        request = self.get_request(request_id)
        if request is None:
            raise RuntimeError("Failed to load created leave request")
        return request

    def cancel_leave(self, request_id: str, today: date) -> LeaveRequest:
        try:
            self.connection.execute("BEGIN")
            row = self.connection.execute(
                "SELECT * FROM leave_requests WHERE request_id = ?",
                (request_id,),
            ).fetchone()
            if row is None:
                raise ValueError("Leave request not found")
            request = self._row_to_request(row)
            if request.status not in {"pending", "approved"}:
                raise ValueError("Only pending or approved requests can be cancelled")
            start = date.fromisoformat(request.start_date)
            if start <= today:
                raise ValueError("Only future leave requests can be cancelled")

            self.connection.execute(
                """
                UPDATE leave_requests
                SET status = 'cancelled'
                WHERE request_id = ?
                """,
                (request_id,),
            )
            self.connection.execute(
                """
                UPDATE leave_balances
                SET balance_days = balance_days + ?
                WHERE employee_id = ? AND leave_type = ?
                """,
                (request.working_days, request.employee_id, request.leave_type),
            )
            self.connection.commit()
        except Exception:
            self.connection.rollback()
            raise

        cancelled = self.get_request(request_id)
        if cancelled is None:
            raise RuntimeError("Failed to load cancelled leave request")
        return cancelled

    @staticmethod
    def _row_to_request(row: sqlite3.Row) -> LeaveRequest:
        return LeaveRequest(
            request_id=row["request_id"],
            employee_id=row["employee_id"],
            leave_type=row["leave_type"],
            start_date=row["start_date"],
            end_date=row["end_date"],
            working_days=int(row["working_days"]),
            status=row["status"],
            created_at=row["created_at"],
        )