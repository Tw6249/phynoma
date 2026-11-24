from app import EventBus, InventoryService, OrderPipeline


def test_basic_order_flow():
    bus = EventBus()
    inv = InventoryService({"BOOK": 5})
    pipe = OrderPipeline(bus, inv, tax_rate=0.1)
    summary = pipe.process_order("ORD-1", "BOOK", 2, 100.0)
    assert summary.order_id == "ORD-1"
    assert summary.total == 110.0
    assert inv.stock_of("BOOK") == 3
