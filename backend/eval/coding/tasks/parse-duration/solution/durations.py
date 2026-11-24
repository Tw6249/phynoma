"""时长工具。"""
import re

UNITS = {"d": 86400, "h": 3600, "m": 60, "s": 1}
_PATTERN = re.compile(r"(?:(\d+)d)?(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?")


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
    if not isinstance(text, str) or not text:
        raise ValueError(f"无效的时长：{text!r}")
    m = _PATTERN.fullmatch(text)
    if not m or not any(g is not None for g in m.groups()):
        raise ValueError(f"无效的时长：{text!r}")
    return sum(int(g) * size for g, size in zip(m.groups(), UNITS.values()) if g is not None)
