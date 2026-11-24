import pytest
from minisql import Database, SqlExecutionError, SqlSyntaxError


@pytest.fixture
def db():
    d = Database()
    d.add_table(
        "employees",
        ["id", "name", "dept", "salary", "bonus"],
        [
            {"id": 1, "name": "O'Brien", "dept": "eng", "salary": 150, "bonus": 20},
            {"id": 2, "name": "Alice", "dept": "eng", "salary": 180, "bonus": None},
            {"id": 3, "name": "Bob", "dept": "sales", "salary": 120, "bonus": 30},
            {"id": 4, "name": "Carol", "dept": "sales", "salary": 120, "bonus": None},
            {"id": 5, "name": "Dave", "dept": "hr", "salary": 100, "bonus": 10},
            {"id": 6, "name": "Eve", "dept": "eng", "salary": 150, "bonus": 5},
        ],
    )
    return d


def test_escaped_single_quote_and_null_comparisons(db):
    r1 = db.query("SELECT id, name FROM employees WHERE name = 'O''Brien'")
    assert r1 == [{"id": 1, "name": "O'Brien"}]

    # Comparing against NULL via = must yield no rows; IS NULL / IS NOT NULL works
    assert db.query("SELECT id FROM employees WHERE bonus = NULL") == []
    r_null = db.query("SELECT name FROM employees WHERE bonus IS NULL ORDER BY name ASC")
    assert r_null == [{"name": "Alice"}, {"name": "Carol"}]
    r_not_null = db.query("SELECT COUNT(*) AS cnt FROM employees WHERE bonus IS NOT NULL")
    assert r_not_null == [{"cnt": 4}]


def test_boolean_precedence_and_parentheses(db):
    # AND binds tighter than OR: dept='hr' OR (dept='sales' AND bonus IS NOT NULL)
    r1 = db.query("SELECT name FROM employees WHERE dept = 'hr' OR dept = 'sales' AND bonus IS NOT NULL ORDER BY name")
    assert [x["name"] for x in r1] == ["Bob", "Dave"]

    # Parentheses override precedence
    r2 = db.query("SELECT name FROM employees WHERE (dept = 'hr' OR dept = 'sales') AND bonus IS NULL")
    assert [x["name"] for x in r2] == ["Carol"]

    # NOT expression
    r3 = db.query("SELECT name FROM employees WHERE NOT dept = 'eng' AND salary >= 120 ORDER BY name")
    assert [x["name"] for x in r3] == ["Bob", "Carol"]


def test_multi_column_order_by_nulls_last_and_limit(db):
    rows = db.query("SELECT name, bonus FROM employees WHERE dept = 'eng' ORDER BY bonus DESC, name ASC")
    # bonus DESC with NULL last: 20 (O'Brien), 5 (Eve), None (Alice)
    assert [r["name"] for r in rows] == ["O'Brien", "Eve", "Alice"]

    rows_asc = db.query("SELECT name FROM employees ORDER BY salary DESC, name ASC LIMIT 3")
    assert [r["name"] for r in rows_asc] == ["Alice", "Eve", "O'Brien"]


def test_group_by_and_count(db):
    rows = db.query("SELECT dept, COUNT(*) AS cnt FROM employees GROUP BY dept ORDER BY cnt DESC, dept ASC")
    assert rows == [
        {"dept": "eng", "cnt": 3},
        {"dept": "sales", "cnt": 2},
        {"dept": "hr", "cnt": 1},
    ]
    total = db.query("SELECT COUNT(*) FROM employees WHERE salary >= 120")
    assert total == [{"COUNT(*)": 5}]


def test_syntax_and_execution_errors(db):
    with pytest.raises(SqlSyntaxError):
        db.query("SELECT name FROM employees WHERE name = 'unterminated")
    with pytest.raises(SqlExecutionError):
        db.query("SELECT nope FROM employees")
    with pytest.raises(SqlExecutionError):
        db.query("SELECT * FROM missing_table")
