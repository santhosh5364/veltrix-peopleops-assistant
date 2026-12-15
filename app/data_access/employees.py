from __future__ import annotations

from dataclasses import dataclass

import sqlite3


@dataclass(frozen=True)
class EmployeeRecord:
    employee_id: str
    full_name: str
    email: str
    phone: str
    region: str
    join_date: str
    level: str
    role: str
    manager_id: str | None


def row_to_employee(row: sqlite3.Row) -> EmployeeRecord:
    return EmployeeRecord(
        employee_id=row["employee_id"],
        full_name=row["full_name"],
        email=row["email"],
        phone=row["phone"],
        region=row["region"],
        join_date=row["join_date"],
        level=row["level"],
        role=row["role"],
        manager_id=row["manager_id"],
    )


def get_employee(
    connection: sqlite3.Connection, employee_id: str
) -> EmployeeRecord | None:
    row = connection.execute(
        "SELECT * FROM employees WHERE employee_id = ?",
        (employee_id,),
    ).fetchone()
    if row is None:
        return None
    return row_to_employee(row)


def list_direct_reports(
    connection: sqlite3.Connection, manager_id: str
) -> list[EmployeeRecord]:
    rows = connection.execute(
        "SELECT * FROM employees WHERE manager_id = ? ORDER BY employee_id",
        (manager_id,),
    ).fetchall()
    return [row_to_employee(row) for row in rows]


def employee_exists(connection: sqlite3.Connection, employee_id: str) -> bool:
    row = connection.execute(
        "SELECT 1 FROM employees WHERE employee_id = ?",
        (employee_id,),
    ).fetchone()
    return row is not None