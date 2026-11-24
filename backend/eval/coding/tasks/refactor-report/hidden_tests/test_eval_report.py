"""重构题：行为与重构前逐字符一致 + 新函数存在 + 报表函数改为复用 format_row。"""
import inspect


# ---------- 重构前的原始实现（作为行为基准） ----------

def _orig_sales(sales):
    lines = ["销售报表", "-" * 28]
    total = 0
    for name, amount in sales:
        total += amount
        lines.append(f"{name:<16}{'¥' + format(amount, ',.2f'):>12}")
    lines.append("-" * 28)
    lines.append(f"{'合计':<16}{'¥' + format(total, ',.2f'):>12}")
    return "\n".join(lines)


def _orig_expense(expenses):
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


def _orig_profit(sales, expenses):
    income = sum(amount for _, amount in sales)
    cost = sum(amount for _, amount in expenses)
    lines = ["利润报表", "-" * 28]
    lines.append(f"{'收入':<16}{'¥' + format(income, ',.2f'):>12}")
    lines.append(f"{'支出':<16}{'¥' + format(cost, ',.2f'):>12}")
    lines.append("-" * 28)
    lines.append(f"{'利润':<16}{'¥' + format(income - cost, ',.2f'):>12}")
    return "\n".join(lines)


SALES = [("咖啡豆", 1234.5), ("滤纸", 12), ("手冲壶", 389.99), ("Gift Card", 1000000)]
EXPENSES = [("房租", 8000), ("水电", 0), ("人工", 12345.678), ("杂项", 0.5)]
LOSS_EXPENSES = [("房租", 2000000)]


def test_sales_report_identical():
    from report import sales_report
    assert sales_report(SALES) == _orig_sales(SALES)
    assert sales_report([]) == _orig_sales([])


def test_expense_report_identical():
    from report import expense_report
    assert expense_report(EXPENSES) == _orig_expense(EXPENSES)


def test_profit_report_identical_including_loss():
    from report import profit_report
    assert profit_report(SALES, EXPENSES) == _orig_profit(SALES, EXPENSES)
    assert profit_report(SALES, LOSS_EXPENSES) == _orig_profit(SALES, LOSS_EXPENSES)


def test_format_money():
    from report import format_money
    assert format_money(1234.5) == "¥1,234.50"
    assert format_money(0) == "¥0.00"
    assert format_money(-3) == "¥-3.00"


def test_format_row():
    from report import format_row
    assert format_row("咖啡", 12.5) == f"{'咖啡':<16}{'¥12.50':>12}"
    assert format_row("合计", 1234567.891) == f"{'合计':<16}{'¥1,234,567.89':>12}"


def test_reports_reuse_format_row():
    import report
    for fn in (report.sales_report, report.expense_report, report.profit_report):
        src = inspect.getsource(fn)
        called_directly = "format_row(" in src
        # 也接受把公共逻辑再抽到一个辅助函数里、由辅助函数调用 format_row
        helpers = [obj for name, obj in vars(report).items()
                   if inspect.isfunction(obj) and name in src and obj is not fn
                   and "format_row(" in inspect.getsource(obj)]
        assert called_directly or helpers, f"{fn.__name__} 没有复用 format_row"
        assert "',.2f'" not in src and '",.2f"' not in src, f"{fn.__name__} 里仍有重复的金额格式化"
