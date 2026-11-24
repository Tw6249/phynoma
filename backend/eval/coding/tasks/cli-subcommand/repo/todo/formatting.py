"""输出格式。"""


def format_item(item: dict) -> str:
    mark = "x" if item.get("done") else " "
    return f"#{item['id']} [{mark}] {item['text']}"
