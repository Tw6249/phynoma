def test_hours_minutes():
    from durations import parse_duration
    assert parse_duration("1h30m") == 5400


def test_single_units():
    from durations import parse_duration
    assert parse_duration("45s") == 45
    assert parse_duration("2d") == 172800
    assert parse_duration("3m") == 180


def test_all_units():
    from durations import parse_duration
    assert parse_duration("1d2h3m4s") == 93784


def test_zero():
    from durations import parse_duration
    assert parse_duration("0s") == 0


def test_skipping_units():
    from durations import parse_duration
    assert parse_duration("1d5s") == 86405


def test_roundtrip_with_format_duration():
    from durations import format_duration, parse_duration
    for n in (0, 1, 59, 60, 61, 3599, 3600, 86399, 86400, 90061, 1234567):
        assert parse_duration(format_duration(n)) == n


def test_invalid_inputs_raise_value_error():
    from durations import parse_duration
    wrong = []
    for bad in ["", "10", "1x", "h1", "1h1h", "30m1h", "1h 30m", "-5m", "1.5h"]:
        try:
            parse_duration(bad)
            wrong.append(f"{bad!r} 没有报错")
        except ValueError:
            pass
        except Exception as e:  # noqa: BLE001
            wrong.append(f"{bad!r} 抛了 {type(e).__name__}")
    assert not wrong, "；".join(wrong)
