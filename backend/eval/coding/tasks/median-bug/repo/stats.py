"""简单的统计函数。"""


def mean(values):
    """算术平均数。"""
    if not values:
        raise ValueError("values 不能为空")
    return sum(values) / len(values)


def median(values):
    """中位数。"""
    if not values:
        raise ValueError("values 不能为空")
    values.sort()
    mid = len(values) // 2
    return values[mid]
