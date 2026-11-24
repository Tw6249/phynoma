from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .errors import SqlSyntaxError
from .lexer import tokenize


@dataclass
class Query:
    columns: list[str]
    table: str
    where: tuple[str, str, Any] | None = None


def parse(sql: str) -> Query:
    tokens = tokenize(sql)
    if tokens[0].value.upper() != "SELECT":
        raise SqlSyntaxError("expected SELECT")
    idx = 1
    cols: list[str] = []
    while idx < len(tokens) and tokens[idx].value.upper() != "FROM":
        if tokens[idx].kind != "COMMA":
            cols.append(tokens[idx].value)
        idx += 1
    if idx >= len(tokens) - 1:
        raise SqlSyntaxError("missing FROM table")
    table = tokens[idx + 1].value
    return Query(columns=cols, table=table)
