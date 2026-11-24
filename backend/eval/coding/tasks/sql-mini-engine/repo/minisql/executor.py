from __future__ import annotations

from typing import Any

from .errors import SqlExecutionError
from .parser import parse
from .table import Table


class Database:
    def __init__(self) -> None:
        self._tables: dict[str, Table] = {}

    def add_table(self, name: str, columns: list[str], rows: list[dict[str, Any]]) -> None:
        self._tables[name] = Table(name=name, columns=list(columns), rows=[dict(r) for r in rows])

    def get_table(self, name: str) -> Table:
        if name not in self._tables:
            raise SqlExecutionError(f"unknown table: {name}")
        return self._tables[name]

    def query(self, sql: str) -> list[dict[str, Any]]:
        return execute_query(self, sql)


def execute_query(db: Database, sql: str) -> list[dict[str, Any]]:
    q = parse(sql)
    table = db.get_table(q.table)
    cols = table.columns if q.columns == ["*"] else q.columns
    return [{c: row.get(c) for c in cols} for row in table.rows]
