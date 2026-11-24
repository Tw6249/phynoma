from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .bus import EventBus
from .inventory import InventoryService


@dataclass
class OrderSummary:
    order_id: str
    subtotal: float
    tax: float
    total: float
    delivered: int
    errors: int


class OrderPipeline:
    def __init__(self, bus: EventBus, inventory: InventoryService, tax_rate: float = 0.1) -> None:
        self.bus = bus
        self.inventory = inventory
        self.tax_rate = tax_rate
        self.audit_log: list[dict[str, Any]] = []

        self.bus.subscribe("order.created", self._tax_enricher)
        self.bus.subscribe("order.created", self._reserve_handler)
        self.bus.subscribe("order.created", self._audit_handler)
        self.bus.subscribe("order.cancelled", self._cancel_handler)

    def _tax_enricher(self, payload: dict[str, Any]) -> None:
        subtotal = float(payload["subtotal"])
        tax = round(subtotal * self.tax_rate, 2)
        payload["subtotal"] = round(subtotal + tax, 2)
        payload["tax"] = tax

    def _reserve_handler(self, payload: dict[str, Any]) -> None:
        self.inventory.reserve(payload["order_id"], payload["sku"], int(payload["qty"]))

    def _audit_handler(self, payload: dict[str, Any]) -> None:
        subtotal = float(payload["subtotal"])
        tax = round(subtotal * self.tax_rate, 2)
        self.audit_log.append({
            "order_id": payload["order_id"],
            "sku": payload["sku"],
            "qty": int(payload["qty"]),
            "subtotal": subtotal,
            "tax": tax,
            "total": round(subtotal + tax, 2),
        })

    def _cancel_handler(self, payload: dict[str, Any]) -> None:
        self.inventory.release(payload["order_id"])

    def process_order(self, order_id: str, sku: str, qty: int, subtotal: float) -> OrderSummary:
        payload = {"order_id": order_id, "sku": sku, "qty": qty, "subtotal": float(subtotal)}
        report = self.bus.publish("order.created", payload)
        tax = round(float(subtotal) * self.tax_rate, 2)
        total = round(float(subtotal) + tax, 2)
        return OrderSummary(
            order_id=order_id,
            subtotal=float(subtotal),
            tax=tax,
            total=total,
            delivered=report.delivered,
            errors=len(report.errors),
        )

    def cancel_order(self, order_id: str) -> int:
        report = self.bus.publish("order.cancelled", {"order_id": order_id})
        return report.delivered
