请在 `workdays.py` 里实现两个函数（使用标准库 `datetime.date`）：

1. `is_business_day(day: date, holidays=()) -> bool`：周一到周五、并且不在 `holidays` 里时返回 `True`。
2. `business_days_between(start: date, end: date, holidays=()) -> int`：统计满足 `start <= d < end`（**包含 start，不包含 end**）的工作日 `d` 的数量。
   - 工作日指周一到周五，并且不在 `holidays` 里；落在周末的节假日不会再额外扣减；`holidays` 里有重复日期时只算一次。
   - `start == end` 时返回 0；`end` 早于 `start` 时抛出 `ValueError`。
   - `holidays` 可以是任意可迭代的 `date` 集合（列表、集合、元组等）。

例如 2026-11-16 是周一：`business_days_between(date(2026, 11, 16), date(2026, 11, 23)) == 5`。

不要安装任何第三方包。
