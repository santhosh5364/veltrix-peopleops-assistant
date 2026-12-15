from datetime import date

from app.tools.working_days import count_working_days, list_working_dates


def test_excludes_weekends():
    holidays: set[date] = set()
    assert count_working_days(date(2026, 1, 5), date(2026, 1, 11), holidays) == 5


def test_excludes_holidays():
    holidays = {date(2026, 1, 7)}
    assert count_working_days(date(2026, 1, 5), date(2026, 1, 9), holidays) == 4


def test_range_spanning_weekend_and_holiday():
    holidays = {date(2026, 1, 1)}
    days = list_working_dates(date(2026, 1, 1), date(2026, 1, 6), holidays)
    assert days == [
        date(2026, 1, 2),
        date(2026, 1, 5),
        date(2026, 1, 6),
    ]


def test_zero_when_end_before_start():
    assert count_working_days(date(2026, 2, 10), date(2026, 2, 1), set()) == 0
