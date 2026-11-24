"""工作日计算。"""
from datetime import date, timedelta


def is_business_day(day: date, holidays=()) -> bool:
    return day.weekday() < 5 and day not in set(holidays)


def business_days_between(start: date, end: date, holidays=()) -> int:
    if end < start:
        raise ValueError("end 不能早于 start")
    off = set(holidays)
    count, d = 0, start
    while d < end:
        if d.weekday() < 5 and d not in off:
            count += 1
        d += timedelta(days=1)
    return count
