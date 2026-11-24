from __future__ import annotations

from dataclasses import dataclass

from .errors import SqlSyntaxError


@dataclass(frozen=True)
class Token:
    kind: str
    value: str


def tokenize(sql: str) -> list[Token]:
    tokens: list[Token] = []
    for part in sql.replace(",", " , ").split():
        if part == ",":
            tokens.append(Token("COMMA", ","))
        elif part == "*":
            tokens.append(Token("STAR", "*"))
        elif part == "=":
            tokens.append(Token("OP", "="))
        elif part.startswith("'") and part.endswith("'"):
            tokens.append(Token("STRING", part[1:-1]))
        elif part.isdigit():
            tokens.append(Token("NUMBER", part))
        else:
            tokens.append(Token("IDENT", part))
    if not tokens:
        raise SqlSyntaxError("empty query")
    return tokens
