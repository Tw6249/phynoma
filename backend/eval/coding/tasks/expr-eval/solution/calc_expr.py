"""四则运算表达式求值：递归下降解析。

expr   := term (('+' | '-') term)*
term   := factor (('*' | '/') factor)*
factor := '-' factor | NUMBER | '(' expr ')'
"""
import re

_TOKEN = re.compile(r"\s*(?:(\d+(?:\.\d+)?)|(.))")


def _tokenize(expr: str) -> list[str]:
    tokens = []
    pos = 0
    expr = expr.rstrip()
    while pos < len(expr):
        m = _TOKEN.match(expr, pos)
        if not m:
            raise ValueError(f"无法识别：{expr[pos:]!r}")
        number, op = m.groups()
        if number is not None:
            tokens.append(number)
        elif op in "+-*/()":
            tokens.append(op)
        else:
            raise ValueError(f"不支持的字符：{op!r}")
        pos = m.end()
    return tokens


class _Parser:
    def __init__(self, tokens: list[str]):
        self.tokens = tokens
        self.i = 0

    def peek(self):
        return self.tokens[self.i] if self.i < len(self.tokens) else None

    def take(self):
        tok = self.peek()
        if tok is None:
            raise ValueError("表达式不完整")
        self.i += 1
        return tok

    def expr(self) -> float:
        value = self.term()
        while self.peek() in ("+", "-"):
            op = self.take()
            rhs = self.term()
            value = value + rhs if op == "+" else value - rhs
        return value

    def term(self) -> float:
        value = self.factor()
        while self.peek() in ("*", "/"):
            op = self.take()
            rhs = self.factor()
            if op == "*":
                value *= rhs
            else:
                if rhs == 0:
                    raise ZeroDivisionError("除数为 0")
                value /= rhs
        return value

    def factor(self) -> float:
        tok = self.take()
        if tok == "-":
            return -self.factor()
        if tok == "(":
            value = self.expr()
            if self.take() != ")":
                raise ValueError("缺少右括号")
            return value
        if tok[0].isdigit():
            return float(tok)
        raise ValueError(f"意外的记号：{tok!r}")


def evaluate(expr: str) -> float:
    """计算表达式，例如 evaluate("2 * (3 + 4)") == 14.0。"""
    if not isinstance(expr, str):
        raise ValueError("表达式必须是字符串")
    tokens = _tokenize(expr)
    if not tokens:
        raise ValueError("空表达式")
    parser = _Parser(tokens)
    value = parser.expr()
    if parser.peek() is not None:
        raise ValueError(f"多余的记号：{parser.peek()!r}")
    return float(value)
