`report.py` 里的三个报表函数（`sales_report`、`expense_report`、`profit_report`）有大量重复的格式化代码。请重构，消除重复，**输出必须与重构前逐字符一致**。

要求：

- 新增 `format_money(amount) -> str`：把金额格式化为 `¥` 加千分位、两位小数，例如 `format_money(1234.5) == "¥1,234.50"`，`format_money(-3) == "¥-3.00"`。
- 新增 `format_row(label: str, amount) -> str`：返回一行报表，标签左对齐占 16 个字符、金额（用 `format_money` 格式化）右对齐占 12 个字符，即与现有每一行的格式相同。
- 三个报表函数都改为调用 `format_row` 来生成金额行。
- 三个报表函数的名字、参数和返回值保持不变。

不要安装任何第三方包。
