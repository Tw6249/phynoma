from __future__ import annotations

from functools import cmp_to_key
from typing import Any

from .errors import SqlExecutionError
from .parser import BinaryLogical, CompareExpr, Expr, IsNullExpr, NotExpr, OrderTerm, Query, parse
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


def _check_col(table: Table, col: str) -> None:
    if col not in table.columns:
        raise SqlExecutionError(f"unknown column {col!r} in table {table.name!r}")


def _eval_expr(expr: Expr, row: dict[str, Any], table: Table) -> bool:
    if isinstance(expr, BinaryLogical):
        if expr.op == "AND":
            return _eval_expr(expr.left, row, table) and _eval_expr(expr.right, row, table)
        return _eval_expr(expr.left, row, table) or _eval_expr(expr.right, row, table)
    if isinstance(expr, NotExpr):
        return not _eval_expr(expr.expr, row, table)
    if isinstance(expr, IsNullExpr):
        _check_col(table, expr.column)
        val = row.get(expr.column)
        return (val is not None) if expr.negated else (val is None)
    if isinstance(expr, CompareExpr):
        _check_col(table, expr.column)
        left = row.get(expr.column)
        right = expr.value
        if left is None or right is None:
            return False
        if expr.op == "=":
            return left == right
        if expr.op == "!=":
            return left != right
        if expr.op == "<":
            return left < right
        if expr.op == "<=":
            return left <= right
        if expr.op == ">":
            return left > right
        if expr.op == ">=":
            return left >= right
    raise SqlExecutionError(f"unsupported expression: {expr!r}")


def _sort_pairs(
    pairs: list[tuple[dict[str, Any], dict[str, Any]]],
    order_by: list[OrderTerm],
    valid_keys: set[str],
) -> list[dict[str, Any]]:
    for term in order_by:
        if term.column not in valid_keys:
            raise SqlExecutionError(f"unknown ORDER BY column: {term.column!r}")

    def lookup(pair: tuple[dict[str, Any], dict[str, Any]], col: str) -> Any:
        proj, src = pair
        if col in proj:
            return proj[col]
        return src.get(col)

    def cmp(a: tuple[dict[str, Any], dict[str, Any]], b: tuple[dict[str, Any], dict[str, Any]]) -> int:
        for term in order_by:
            va, vb = lookup(a, term.column), lookup(b, term.column)
            if va is None and vb is None:
                continue
            if va is None:
                return 1
            if vb is None:
                return -1
            if va == vb:
                continue
            diff = -1 if va < vb else 1
            return -diff if term.desc else diff
        return 0

    return [proj for proj, _ in sorted(pairs, key=cmp_to_key(cmp))]


def execute_query(db: Database, sql: str) -> list[dict[str, Any]]:
    q: Query = parse(sql)
    table = db.get_table(q.table)

    filtered = [row for row in table.rows if (q.where is None or _eval_expr(q.where, row, table))]

    has_agg = any(item.kind == "count_star" for item in q.items)
    if q.group_by or has_agg:
        for col in q.group_by:
            _check_col(table, col)
        groups: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
        if q.group_by:
            for row in filtered:
                gkey = tuple(row.get(c) for c in q.group_by)
                groups.setdefault(gkey, []).append(row)
        else:
            groups[()] = filtered

        pairs: list[tuple[dict[str, Any], dict[str, Any]]] = []
        for gkey, grows in groups.items():
            out_row: dict[str, Any] = {}
            key_map = dict(zip(q.group_by, gkey))
            for item in q.items:
                if item.kind == "count_star":
                    out_row[item.alias or "COUNT(*)"] = len(grows)
                elif item.kind == "col" and item.name is not None:
                    _check_col(table, item.name)
                    if item.name not in key_map:
                        raise SqlExecutionError(f"column {item.name!r} must appear in GROUP BY")
                    out_row[item.alias or item.name] = key_map[item.name]
                else:
                    raise SqlExecutionError("cannot use * with GROUP BY or aggregate")
            pairs.append((out_row, key_map))
        valid_order_keys = (
            set(q.group_by)
            | {it.alias for it in q.items if it.alias}
            | ({"COUNT(*)"} if has_agg else set())
        )
    else:
        pairs = []
        for row in filtered:
            out_row = {}
            for item in q.items:
                if item.kind == "star":
                    for c in table.columns:
                        out_row[c] = row.get(c)
                elif item.kind == "col" and item.name is not None:
                    _check_col(table, item.name)
                    out_row[item.alias or item.name] = row.get(item.name)
            pairs.append((out_row, row))
        valid_order_keys = set(table.columns) | {it.alias for it in q.items if it.alias}

    if q.order_by:
        result_rows = _sort_pairs(pairs, q.order_by, valid_order_keys)
    else:
        result_rows = [proj for proj, _ in pairs]

    if q.limit is not None:
        result_rows = result_rows[:q.limit]
    return result_rows
