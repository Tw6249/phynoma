from datetime import date

import pytest

MON = date(2026, 11, 16)
WED = date(2026, 11, 18)
FRI = date(2026, 11, 20)
SAT = date(2026, 11, 21)
NEXT_MON = date(2026, 11, 23)


def test_full_week():
    from workdays import business_days_between
    assert business_days_between(MON, NEXT_MON) == 5


def test_same_day_is_zero():
    from workdays import business_days_between
    assert business_days_between(WED, WED) == 0


def test_friday_to_monday_counts_friday_only():
    from workdays import business_days_between
    assert business_days_between(FRI, NEXT_MON) == 1
    assert business_days_between(SAT, NEXT_MON) == 0


def test_holiday_on_weekday_is_excluded():
    from workdays import business_days_between
    assert business_days_between(MON, NEXT_MON, [WED]) == 4


def test_weekend_holiday_and_duplicates_do_not_double_count():
    from workdays import business_days_between
    assert business_days_between(MON, NEXT_MON, (SAT, WED, WED)) == 4
    assert business_days_between(MON, NEXT_MON, {SAT}) == 5


def test_end_before_start_raises():
    from workdays import business_days_between
    with pytest.raises(ValueError):
        business_days_between(NEXT_MON, MON)


def test_multi_week_span():
    from workdays import business_days_between
    assert business_days_between(date(2026, 11, 2), date(2026, 11, 30)) == 20


def test_is_business_day():
    from workdays import is_business_day
    assert is_business_day(MON)
    assert not is_business_day(SAT)
    assert not is_business_day(WED, [WED])
