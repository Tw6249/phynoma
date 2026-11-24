购物车的结算金额不对：给购物车设置了折扣以后，顾客实际被多扣了钱。

约定如下：

- `Cart(discount_rate=0.0)`：`discount_rate` 是 0 到 1 之间的折扣率，例如 `0.1` 表示减 10%。
- `Cart.add(name, unit_price, quantity=1)`：加入商品。
- `Cart.subtotal()`：返回**未打折**的商品小计，也就是所有商品「单价 × 数量」之和。
- `Cart.total()`：返回小计按 `discount_rate` 打折后、四舍五入到两位小数的应付金额。
- `pricing.line_total(unit_price, quantity)` 返回单价 × 数量；`pricing.apply_discount(amount, rate)` 返回打折后的金额，`rate` 不在 `[0, 1)` 范围内时抛 `ValueError`。

请找出并修复问题，问题可能不只出现在一个文件里。不要安装任何第三方包。
