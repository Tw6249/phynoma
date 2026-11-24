"""价格计算。"""


def apply_discount(amount, rate):
    """按折扣率打折。rate 为 0~1 之间的折扣率，例如 0.1 表示减 10%。"""
    if not 0 <= rate < 1:
        raise ValueError("rate 必须在 [0, 1) 之间")
    return amount * (1 - rate)


def line_total(unit_price, quantity, discount_rate=0.0):
    """一行商品的金额。"""
    return apply_discount(unit_price * quantity, discount_rate)
