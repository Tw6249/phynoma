"""文本小工具。"""


def truncate(text, limit, suffix="…"):
    """超过 limit 个字符时截断并加上 suffix，结果总长度等于 limit；否则原样返回。"""
    if len(text) <= limit:
        return text
    keep = max(limit - len(suffix), 0)
    return (text[:keep] + suffix)[:limit]


def word_count(text):
    """统计单词数：按任意空白分隔，连续空白视为一个分隔；空文本返回 0。"""
    return len(text.split())


def title_case(text):
    """每个单词首字母大写、其余小写，单词之间用单个空格连接。"""
    return " ".join(w.capitalize() for w in text.split())
