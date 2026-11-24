"""工作日计算。"""
from datetime import date


def is_business_day(day: date, holidays=()) -> bool:
    raise NotImplementedError


def business_days_between(start: date, end: date, holidays=()) -> int:
    raise NotImplementedError
