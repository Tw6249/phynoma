from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .errors import SqlSyntaxError
from .lexer import Token, tokenize


@dataclass
class SelectItem:
    kind: str  # "star" | "col" | "count_star"
    name: str | None = None
    alias: str | None = None


@dataclass
class OrderTerm:
    column: str
    desc: bool = False


@dataclass
class Expr:
    pass


@dataclass
class BinaryLogical(Expr):
    op: str  # "AND" | "OR"
    left: Expr
    right: Expr


@dataclass
class NotExpr(Expr):
    expr: Expr


@dataclass
class CompareExpr(Expr):
    column: str
    op: str
    value: Any


@dataclass
class IsNullExpr(Expr):
    column: str
    negated: bool = False


@dataclass
class Query:
    items: list[SelectItem]
    table: str
    where: Expr | None = None
    group_by: list[str] = field(default_factory=list)
    order_by: list[OrderTerm] = field(default_factory=list)
    limit: int | None = None


class _Parser:
    def __init__(self, tokens: list[Token]) -> None:
        self.tokens = tokens
        self.pos = 0

    def cur(self) -> Token:
        return self.tokens[self.pos]

    def advance(self) -> Token:
        tok = self.tokens[self.pos]
        if tok.kind != "EOF":
            self.pos += 1
        return tok

    def match_kw(self, kw: str) -> bool:
        if self.cur().kind == "KEYWORD" and self.cur().value == kw:
            self.advance()
            return True
        return False

    def expect_kw(self, kw: str) -> None:
        if not self.match_kw(kw):
            raise SqlSyntaxError(f"expected {kw}, got {self.cur().value!r}")

    def expect_kind(self, kind: str) -> Token:
        tok = self.cur()
        if tok.kind != kind:
            raise SqlSyntaxError(f"expected {kind}, got {tok.kind}({tok.value!r})")
        return self.advance()

    def parse_query(self) -> Query:
        self.expect_kw("SELECT")
        items = self._parse_select_items()
        self.expect_kw("FROM")
        table = self.expect_kind("IDENT").value

        where = None
        if self.match_kw("WHERE"):
            where = self._parse_or()

        group_by: list[str] = []
        if self.match_kw("GROUP"):
            self.expect_kw("BY")
            group_by.append(self.expect_kind("IDENT").value)
            while self.cur().kind == "COMMA":
                self.advance()
                group_by.append(self.expect_kind("IDENT").value)

        order_by: list[OrderTerm] = []
        if self.match_kw("ORDER"):
            self.expect_kw("BY")
            order_by.append(self._parse_order_term())
            while self.cur().kind == "COMMA":
                self.advance()
                order_by.append(self._parse_order_term())

        limit = None
        if self.match_kw("LIMIT"):
            num_tok = self.expect_kind("NUMBER")
            if "." in num_tok.value or int(num_tok.value) < 0:
                raise SqlSyntaxError("LIMIT must be a non-negative integer")
            limit = int(num_tok.value)

        if self.cur().kind != "EOF":
            raise SqlSyntaxError(f"unexpected token: {self.cur().value!r}")
        return Query(items=items, table=table, where=where, group_by=group_by, order_by=order_by, limit=limit)

    def _parse_select_items(self) -> list[SelectItem]:
        items: list[SelectItem] = []
        while True:
            tok = self.cur()
            if tok.kind == "STAR":
                self.advance()
                items.append(SelectItem(kind="star"))
            elif tok.kind == "KEYWORD" and tok.value == "COUNT":
                self.advance()
                self.expect_kind("LPAREN")
                self.expect_kind("STAR")
                self.expect_kind("RPAREN")
                alias = None
                if self.match_kw("AS"):
                    alias = self.expect_kind("IDENT").value
                items.append(SelectItem(kind="count_star", alias=alias))
            elif tok.kind == "IDENT":
                col = self.advance().value
                alias = None
                if self.match_kw("AS"):
                    alias = self.expect_kind("IDENT").value
                items.append(SelectItem(kind="col", name=col, alias=alias))
            else:
                raise SqlSyntaxError(f"invalid SELECT item: {tok.value!r}")
            if self.cur().kind == "COMMA":
                self.advance()
                continue
            break
        return items

    def _parse_order_term(self) -> OrderTerm:
        col = self.expect_kind("IDENT").value
        desc = False
        if self.match_kw("ASC"):
            desc = False
        elif self.match_kw("DESC"):
            desc = True
        return OrderTerm(column=col, desc=desc)

    def _parse_or(self) -> Expr:
        node = self._parse_and()
        while self.match_kw("OR"):
            node = BinaryLogical("OR", node, self._parse_and())
        return node

    def _parse_and(self) -> Expr:
        node = self._parse_not()
        while self.match_kw("AND"):
            node = BinaryLogical("AND", node, self._parse_not())
        return node

    def _parse_not(self) -> Expr:
        if self.match_kw("NOT"):
            return NotExpr(self._parse_not())
        return self._parse_primary()

    def _parse_primary(self) -> Expr:
        if self.cur().kind == "LPAREN":
            self.advance()
            inner = self._parse_or()
            self.expect_kind("RPAREN")
            return inner
        col = self.expect_kind("IDENT").value
        if self.match_kw("IS"):
            neg = self.match_kw("NOT")
            self.expect_kw("NULL")
            return IsNullExpr(column=col, negated=neg)
        op = self.expect_kind("OP").value
        val = self._parse_literal()
        return CompareExpr(column=col, op=op, value=val)

    def _parse_literal(self) -> Any:
        tok = self.cur()
        if tok.kind == "STRING":
            self.advance()
            return tok.value
        if tok.kind == "NUMBER":
            self.advance()
            return float(tok.value) if "." in tok.value else int(tok.value)
        if tok.kind == "KEYWORD" and tok.value == "NULL":
            self.advance()
            return None
        raise SqlSyntaxError(f"expected literal value, got {tok.value!r}")


def parse(sql: str) -> Query:
    return _Parser(tokenize(sql)).parse_query()
