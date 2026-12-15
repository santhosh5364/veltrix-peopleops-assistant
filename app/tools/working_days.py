from __future__ import annotations

from datetime import date, timedelta


def count_working_days(
    start_date: date,
    end_date: date,
    holidays: set[date],
) -> int:
    if end_date < start_date:
        return 0
    current = start_date
    total = 0
    while current <= end_date:
        if current.weekday() < 5 and current not in holidays:
            total += 1
        current += timedelta(days=1)
    return total


def list_working_dates(
    start_date: date,
    end_date: date,
    holidays: set[date],
) -> list[date]:
    if end_date < start_date:
        return []
    current = start_date
    dates: list[date] = []
    while current <= end_date:
        if current.weekday() < 5 and current not in holidays:
            dates.append(current)
        current += timedelta(days=1)
    return dates
