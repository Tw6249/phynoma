import ast
from pathlib import Path

import pytest


def ev(s):
    from calc_expr import evaluate
    return evaluate(s)


def test_basic_and_returns_float():
    assert ev("1 + 2") == pytest.approx(3)
    assert isinstance(ev("1+1"), float)


def test_precedence_and_parentheses():
    assert ev("2 + 3 * 4") == pytest.approx(14)
    assert ev("(2 + 3) * 4") == pytest.approx(20)
    assert ev("2*(3+(4-1))") == pytest.approx(12)


def test_left_associativity():
    assert ev("10 - 4 - 3") == pytest.approx(3)
    assert ev("100 / 10 / 5") == pytest.approx(2)


def test_unary_minus():
    assert ev("-3 + 5") == pytest.approx(2)
    assert ev("-(2 + 3)") == pytest.approx(-5)
    assert ev("2 * -3") == pytest.approx(-6)
    assert ev("--4") == pytest.approx(4)


def test_decimals_and_whitespace():
    assert ev("1.5 * 2") == pytest.approx(3.0)
    assert ev("  7  ") == pytest.approx(7)
    assert ev("3.25") == pytest.approx(3.25)
    assert ev("1 / 4") == pytest.approx(0.25)


def test_division_by_zero():
    with pytest.raises(ZeroDivisionError):
        ev("1 / 0")
    with pytest.raises(ZeroDivisionError):
        ev("1 / (2 - 2)")


def test_invalid_expressions():
    wrong = []
    for bad in ["", "   ", "1 +", "(1 + 2", "1 + 2)", "2 3", "abc", "1 ** 2", "5 % 2", "()", "* 3"]:
        try:
            ev(bad)
            wrong.append(f"{bad!r} 没有报错")
        except ValueError:
            pass
        except Exception as e:  # noqa: BLE001
            wrong.append(f"{bad!r} 抛了 {type(e).__name__}")
    assert not wrong, "；".join(wrong)


def test_does_not_use_eval_exec_compile():
    """只禁止内置的 eval/exec/compile（re.compile 等不算）。"""
    import calc_expr  # noqa: F401  确保模块存在
    tree = ast.parse(Path("calc_expr.py").read_text(encoding="utf-8"))
    banned = {"eval", "exec", "compile"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            f = node.func
            if isinstance(f, ast.Name):
                assert f.id not in banned, f"不允许调用 {f.id}"
            elif isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) \
                    and f.value.id in ("builtins", "__builtins__"):
                assert f.attr not in banned, f"不允许调用 {f.value.id}.{f.attr}"
