import pytest


def new(cap):
    from lru import LRUCache
    return LRUCache(cap)


def test_put_and_get():
    c = new(2)
    c.put("a", 1)
    c.put("b", 2)
    assert c.get("a") == 1 and c.get("b") == 2
    assert len(c) == 2


def test_missing_key_returns_default():
    c = new(1)
    assert c.get("x") is None
    assert c.get("x", 42) == 42


def test_evicts_least_recently_used():
    c = new(2)
    c.put("a", 1)
    c.put("b", 2)
    c.put("c", 3)
    assert "a" not in c and c.get("b") == 2 and c.get("c") == 3
    assert len(c) == 2


def test_get_refreshes_recency():
    c = new(2)
    c.put("a", 1)
    c.put("b", 2)
    c.get("a")
    c.put("c", 3)
    assert "b" not in c and "a" in c and "c" in c


def test_update_existing_key_refreshes_and_does_not_grow():
    c = new(2)
    c.put("a", 1)
    c.put("b", 2)
    c.put("a", 10)
    assert len(c) == 2
    c.put("c", 3)
    assert c.get("a") == 10 and "b" not in c


def test_contains_does_not_refresh():
    c = new(2)
    c.put("a", 1)
    c.put("b", 2)
    assert "a" in c
    c.put("c", 3)
    assert "a" not in c


def test_keys_order_oldest_first():
    c = new(3)
    c.put("a", 1)
    c.put("b", 2)
    c.put("c", 3)
    c.get("a")
    assert list(c.keys()) == ["b", "c", "a"]


def test_invalid_capacity():
    for cap in (0, -1):
        with pytest.raises(ValueError):
            new(cap)
