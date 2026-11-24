请在 `durations.py` 里实现 `parse_duration(text: str) -> int`，把紧凑的时长字符串解析成秒数，作为现有 `format_duration` 的逆运算。

格式规则：

- 由一个或多个「非负整数 + 单位」片段直接拼接而成，单位只有小写的 `d`（天）、`h`（小时）、`m`（分钟）、`s`（秒）。
- 每个单位最多出现一次，并且必须按 `d`、`h`、`m`、`s` 的顺序出现（可以跳过某些单位）。
- 不允许空格、正负号、小数，也不允许没有单位的纯数字。

例如：`parse_duration("1h30m") == 5400`，`parse_duration("45s") == 45`，`parse_duration("2d") == 172800`，`parse_duration("0s") == 0`。对任意非负整数 `n`，`parse_duration(format_duration(n)) == n`。

不符合格式的输入（例如 `""`、`"10"`、`"1x"`、`"h1"`、`"1h1h"`、`"30m1h"`、`"1h 30m"`、`"-5m"`、`"1.5h"`）一律抛出 `ValueError`。

不要安装任何第三方包。
