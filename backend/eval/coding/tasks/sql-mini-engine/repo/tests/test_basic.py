from minisql import Database


def test_select_all():
    db = Database()
    db.add_table("users", ["id", "name"], [{"id": 1, "name": "Alice"}])
    assert db.query("SELECT * FROM users") == [{"id": 1, "name": "Alice"}]
