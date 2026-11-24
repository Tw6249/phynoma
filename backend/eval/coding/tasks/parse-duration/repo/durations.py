"""时长工具。"""

UNITS = {"d": 86400, "h": 3600, "m": 60, "s": 1}


def format_duration(seconds: int) -> str:
    """把秒数格式化为紧凑字符串，例如 5400 -> '1h30m'，0 -> '0s'。"""
    if seconds < 0:
        raise ValueError("seconds 不能为负")
    if seconds == 0:
        return "0s"
    parts = []
    for unit, size in UNITS.items():
        n, seconds = divmod(seconds, size)
        if n:
            parts.append(f"{n}{unit}")
    return "".join(parts)


def parse_duration(text: str) -> int:
    """把 '1h30m' 这样的字符串解析成秒数（format_duration 的逆运算）。"""
    raise NotImplementedError
