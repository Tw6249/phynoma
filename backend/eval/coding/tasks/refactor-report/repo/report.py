"""文本报表。三个函数里有大量重复的格式化代码。"""


def sales_report(sales):
    """sales: [(商品名, 金额)]"""
    lines = ["销售报表", "-" * 28]
    total = 0
    for name, amount in sales:
        total += amount
        lines.append(f"{name:<16}{'¥' + format(amount, ',.2f'):>12}")
    lines.append("-" * 28)
    lines.append(f"{'合计':<16}{'¥' + format(total, ',.2f'):>12}")
    return "\n".join(lines)


def expense_report(expenses):
    """expenses: [(类别, 金额)]，金额为 0 的类别不显示。"""
    lines = ["支出报表", "-" * 28]
    total = 0
    for category, amount in expenses:
        if amount == 0:
            continue
        total += amount
        lines.append(f"{category:<16}{'¥' + format(amount, ',.2f'):>12}")
    lines.append("-" * 28)
    lines.append(f"{'合计':<16}{'¥' + format(total, ',.2f'):>12}")
    return "\n".join(lines)


def profit_report(sales, expenses):
    """收入、支出与利润汇总。"""
    income = sum(amount for _, amount in sales)
    cost = sum(amount for _, amount in expenses)
    lines = ["利润报表", "-" * 28]
    lines.append(f"{'收入':<16}{'¥' + format(income, ',.2f'):>12}")
    lines.append(f"{'支出':<16}{'¥' + format(cost, ',.2f'):>12}")
    lines.append("-" * 28)
    lines.append(f"{'利润':<16}{'¥' + format(income - cost, ',.2f'):>12}")
    return "\n".join(lines)
