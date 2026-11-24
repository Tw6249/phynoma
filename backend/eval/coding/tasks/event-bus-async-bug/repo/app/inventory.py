from __future__ import annotations


class InsufficientStockError(RuntimeError):
    pass


class InventoryService:
    def __init__(self, initial_stock: dict[str, int] | None = None) -> None:
        self._stock: dict[str, int] = dict(initial_stock or {})
        self._reservations: dict[str, tuple[str, int]] = {}

    def stock_of(self, sku: str) -> int:
        return self._stock.get(sku, 0)

    def reserve(self, order_id: str, sku: str, qty: int) -> bool:
        available = self._stock.get(sku, 0)
        if available < qty:
            raise InsufficientStockError(f"Insufficient stock for {sku}: need {qty}, have {available}")
        self._stock[sku] = available - qty
        self._reservations[order_id] = (sku, qty)
        return True

    def release(self, order_id: str) -> bool:
        if order_id not in self._reservations:
            return False
        sku, qty = self._reservations[order_id]
        self._stock[sku] = self._stock.get(sku, 0) + qty
        return True
