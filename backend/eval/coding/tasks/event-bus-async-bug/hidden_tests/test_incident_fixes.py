import pytest
from app import EventBus, HandlerError, InventoryService, OrderPipeline


def test_reentrant_unsubscribe_and_subscribe_snapshot():
    bus = EventBus()
    seen = []

    def late_handler(p):
        seen.append("late")

    def first(p):
        seen.append("first")
        bus.unsubscribe("evt", first)
        bus.subscribe("evt", late_handler)

    def second(p):
        seen.append("second")

    def third(p):
        seen.append("third")

    bus.subscribe("evt", first)
    bus.subscribe("evt", second)
    bus.subscribe("evt", third)

    rep1 = bus.publish("evt", {"id": 1})
    assert seen == ["first", "second", "third"]
    assert rep1.delivered == 3
    assert rep1.errors == []

    seen.clear()
    rep2 = bus.publish("evt", {"id": 2})
    assert seen == ["second", "third", "late"]
    assert rep2.delivered == 3


def test_handler_exception_isolation():
    bus = EventBus()
    ran = []

    def broken(p):
        raise RuntimeError("SMTP timeout")

    def healthy(p):
        ran.append(p["x"])

    bus.subscribe("ping", broken)
    bus.subscribe("ping", healthy)
    rep = bus.publish("ping", {"x": 42})
    assert ran == [42]
    assert rep.delivered == 1
    assert len(rep.errors) == 1
    assert isinstance(rep.errors[0], HandlerError)
    assert "broken" in rep.errors[0].handler
    assert isinstance(rep.errors[0].error, RuntimeError)


def test_payload_deep_isolation():
    bus = EventBus()
    observed = []

    def mutator(p):
        p["subtotal"] = 9999
        p["meta"]["tags"].append("corrupted")

    def reader(p):
        observed.append((p["subtotal"], list(p["meta"]["tags"])))

    bus.subscribe("order", mutator)
    bus.subscribe("order", reader)
    original = {"subtotal": 100.0, "meta": {"tags": ["vip"]}}
    bus.publish("order", original)
    assert observed == [(100.0, ["vip"])]
    assert original == {"subtotal": 100.0, "meta": {"tags": ["vip"]}}


def test_inventory_idempotent_reserve_and_release():
    inv = InventoryService({"WIDGET": 10})
    with pytest.raises(ValueError):
        inv.reserve("BAD-0", "WIDGET", 0)
    with pytest.raises(ValueError):
        inv.reserve("BAD-1", "WIDGET", -2)

    assert inv.reserve("ORD-1", "WIDGET", 3) is True
    assert inv.stock_of("WIDGET") == 7
    # Duplicate retry must not deduct again
    assert inv.reserve("ORD-1", "WIDGET", 3) is False
    assert inv.stock_of("WIDGET") == 7

    # Release once, second release is a no-op
    assert inv.release("ORD-1") is True
    assert inv.stock_of("WIDGET") == 10
    assert inv.release("ORD-1") is False
    assert inv.stock_of("WIDGET") == 10
    assert inv.release("UNKNOWN") is False


def test_pipeline_audit_accuracy_and_notifier_failure():
    bus = EventBus()
    inv = InventoryService({"LAPTOP": 5})
    pipe = OrderPipeline(bus, inv, tax_rate=0.1)

    def flaky_webhook(p):
        raise ConnectionError("downstream unavailable")

    bus.subscribe("order.created", flaky_webhook)
    summary = pipe.process_order("ORD-9", "LAPTOP", 2, 100.0)
    assert summary.subtotal == 100.0
    assert summary.tax == 10.0
    assert summary.total == 110.0
    assert summary.errors == 1
    assert summary.delivered == 3
    assert inv.stock_of("LAPTOP") == 3
    assert len(pipe.audit_log) == 1
    assert pipe.audit_log[0]["subtotal"] == 100.0
    assert pipe.audit_log[0]["tax"] == 10.0
    assert pipe.audit_log[0]["total"] == 110.0

    # Duplicate order event + duplicate cancel
    pipe.process_order("ORD-9", "LAPTOP", 2, 100.0)
    assert inv.stock_of("LAPTOP") == 3
    pipe.cancel_order("ORD-9")
    pipe.cancel_order("ORD-9")
    assert inv.stock_of("LAPTOP") == 5
