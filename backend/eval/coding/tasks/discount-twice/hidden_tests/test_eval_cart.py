import pytest


def make(rate=0.0):
    from cart import Cart
    c = Cart(discount_rate=rate)
    c.add("咖啡豆", 19.99, 2)
    c.add("滤纸", 5.0, 1)
    return c


def test_total_without_discount():
    assert make().total() == pytest.approx(44.98)


def test_single_item_ten_percent():
    from cart import Cart
    c = Cart(discount_rate=0.1)
    c.add("杯子", 100.0)
    assert c.total() == pytest.approx(90.0)


def test_multiple_items_discount_rounded():
    # 44.98 * 0.9 = 40.482 -> 40.48
    assert make(0.1).total() == pytest.approx(40.48)


def test_subtotal_is_undiscounted():
    assert make(0.2).subtotal() == pytest.approx(44.98)


def test_line_total_two_args():
    from pricing import line_total
    assert line_total(2.5, 4) == pytest.approx(10.0)


def test_apply_discount_still_validates():
    from pricing import apply_discount
    assert apply_discount(200, 0.25) == pytest.approx(150)
    with pytest.raises(ValueError):
        apply_discount(100, 1.5)
