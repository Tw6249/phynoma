"""购物车。"""
from pricing import apply_discount, line_total


class Cart:
    def __init__(self, discount_rate=0.0):
        self.discount_rate = discount_rate
        self.items = []  # [(商品名, 单价, 数量)]

    def add(self, name, unit_price, quantity=1):
        if quantity <= 0:
            raise ValueError("quantity 必须为正数")
        self.items.append((name, unit_price, quantity))

    def subtotal(self):
        """商品小计。"""
        return sum(line_total(price, qty, self.discount_rate) for _, price, qty in self.items)

    def total(self):
        """应付金额：小计打折后保留两位小数。"""
        return round(apply_discount(self.subtotal(), self.discount_rate), 2)
