from __future__ import annotations

from dataclasses import dataclass

from .errors import SqlSyntaxError

KEYWORDS = {
    "SELECT", "FROM", "WHERE", "AND", "OR", "NOT", "IS", "NULL",
    "ORDER", "BY", "ASC", "DESC", "GROUP", "LIMIT", "AS", "COUNT",
}


@dataclass(frozen=True)
class Token:
    kind: str
    value: str


def tokenize(sql: str) -> list[Token]:
    tokens: list[Token] = []
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch.isspace():
            i += 1
            continue
        if ch == ",":
            tokens.append(Token("COMMA", ","))
            i += 1
            continue
        if ch == "(":
            tokens.append(Token("LPAREN", "("))
            i += 1
            continue
        if ch == ")":
            tokens.append(Token("RPAREN", ")"))
            i += 1
            continue
        if ch == "*":
            tokens.append(Token("STAR", "*"))
            i += 1
            continue
        if ch == ";":
            i += 1
            continue
        if ch == "'":
            i += 1
            chars: list[str] = []
            closed = False
            while i < n:
                if sql[i] == "'":
                    if i + 1 < n and sql[i + 1] == "'":
                        chars.append("'")
                        i += 2
                    else:
                        i += 1
                        closed = True
                        break
                else:
                    chars.append(sql[i])
                    i += 1
            if not closed:
                raise SqlSyntaxError("unterminated string literal")
            tokens.append(Token("STRING", "".join(chars)))
            continue
        if ch in ("!", "<", ">", "="):
            two = sql[i:i + 2]
            if two in ("!=", "<=", ">=", "<>"):
                tokens.append(Token("OP", "!=" if two == "<>" else two))
                i += 2
                continue
            if ch in ("=", "<", ">"):
                tokens.append(Token("OP", ch))
                i += 1
                continue
            raise SqlSyntaxError(f"unexpected character: {ch}")
        if ch.isdigit() or (ch == "-" and i + 1 < n and sql[i + 1].isdigit()):
            start = i
            if ch == "-":
                i += 1
            has_dot = False
            while i < n and (sql[i].isdigit() or (sql[i] == "." and not has_dot)):
                if sql[i] == ".":
                    has_dot = True
                i += 1
            tokens.append(Token("NUMBER", sql[start:i]))
            continue
        if ch.isalpha() or ch == "_":
            start = i
            while i < n and (sql[i].isalnum() or sql[i] == "_"):
                i += 1
            word = sql[start:i]
            upper = word.upper()
            if upper in KEYWORDS:
                tokens.append(Token("KEYWORD", upper))
            else:
                tokens.append(Token("IDENT", word))
            continue
        raise SqlSyntaxError(f"unexpected character: {ch!r}")
    if not tokens:
        raise SqlSyntaxError("empty query")
    tokens.append(Token("EOF", ""))
    return tokens
