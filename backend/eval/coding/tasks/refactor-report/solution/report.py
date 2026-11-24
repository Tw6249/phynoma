"""文本报表。"""

SEPARATOR = "-" * 28


def format_money(amount) -> str:
    return "¥" + format(amount, ",.2f")


def format_row(label: str, amount) -> str:
    return f"{label:<16}{format_money(amount):>12}"


def _report(title: str, rows, total_label: str, total) -> str:
    lines = [title, SEPARATOR]
    lines += [format_row(label, amount) for label, amount in rows]
    lines.append(SEPARATOR)
    lines.append(format_row(total_label, total))
    return "\n".join(lines)


def sales_report(sales):
    """sales: [(商品名, 金额)]"""
    return _report("销售报表", sales, "合计", sum(amount for _, amount in sales))


def expense_report(expenses):
    """expenses: [(类别, 金额)]，金额为 0 的类别不显示。"""
    rows = [(c, a) for c, a in expenses if a != 0]
    return _report("支出报表", rows, "合计", sum(a for _, a in rows))


def profit_report(sales, expenses):
    """收入、支出与利润汇总。"""
    income = sum(amount for _, amount in sales)
    cost = sum(amount for _, amount in expenses)
    return _report("利润报表", [("收入", income), ("支出", cost)], "利润", income - cost)
