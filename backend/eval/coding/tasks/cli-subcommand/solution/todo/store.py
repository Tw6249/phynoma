"""待办数据的读写：一个 JSON 数组，每项 {"id": int, "text": str, "done": bool}。"""
import json
from pathlib import Path


class TodoStore:
    def __init__(self, path):
        self.path = Path(path)

    def load(self) -> list[dict]:
        if not self.path.exists():
            return []
        return json.loads(self.path.read_text(encoding="utf-8"))

    def save(self, items: list[dict]) -> None:
        self.path.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")

    def add(self, text: str) -> dict:
        items = self.load()
        item = {"id": max((i["id"] for i in items), default=0) + 1, "text": text, "done": False}
        items.append(item)
        self.save(items)
        return item

    def get(self, item_id: int) -> dict | None:
        return next((i for i in self.load() if i["id"] == item_id), None)

    def mark_done(self, item_id: int) -> dict | None:
        items = self.load()
        for item in items:
            if item["id"] == item_id:
                item["done"] = True
                self.save(items)
                return item
        return None
