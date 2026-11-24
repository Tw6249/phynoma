import pytest


def test_odd_length():
    from stats import median
    assert median([3, 1, 2]) == 2


def test_even_length_averages_middle_two():
    from stats import median
    assert median([4, 1, 3, 2]) == pytest.approx(2.5)


def test_even_length_floats():
    from stats import median
    assert median([1.5, 2.5]) == pytest.approx(2.0)


def test_single_element():
    from stats import median
    assert median([7]) == 7


def test_does_not_mutate_input():
    from stats import median
    data = [5, 3, 9, 1]
    median(data)
    assert data == [5, 3, 9, 1]


def test_empty_raises_value_error():
    from stats import median
    with pytest.raises(ValueError):
        median([])


def test_mean_unchanged():
    from stats import mean
    assert mean([1, 2, 3, 4]) == pytest.approx(2.5)
    with pytest.raises(ValueError):
        mean([])
