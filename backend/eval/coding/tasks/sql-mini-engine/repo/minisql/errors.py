from __future__ import annotations


class SqlError(Exception):
    pass


class SqlSyntaxError(SqlError):
    pass


class SqlExecutionError(SqlError):
    pass
