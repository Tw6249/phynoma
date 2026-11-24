"""命令行入口：python -m todo.cli --db todo.json <子命令> ..."""
import argparse
import sys

from .formatting import format_item
from .store import TodoStore


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="todo")
    parser.add_argument("--db", default="todo.json", help="数据文件路径")
    sub = parser.add_subparsers(dest="command", required=True)

    add = sub.add_parser("add", help="添加待办")
    add.add_argument("text", help="待办内容")

    sub.add_parser("list", help="列出所有待办")

    done = sub.add_parser("done", help="把待办标记为完成")
    done.add_argument("id", type=int, help="待办编号")
    return parser


def cmd_add(store: TodoStore, args) -> int:
    item = store.add(args.text)
    print(f"已添加 #{item['id']}: {item['text']}")
    return 0


def cmd_list(store: TodoStore, args) -> int:
    items = store.load()
    if not items:
        print("（空）")
    for item in items:
        print(format_item(item))
    return 0


def cmd_done(store: TodoStore, args) -> int:
    item = store.get(args.id)
    if item is None:
        print(f"找不到 #{args.id}", file=sys.stderr)
        return 1
    if item.get("done"):
        print(f"#{args.id} 已经完成")
        return 0
    item = store.mark_done(args.id)
    print(f"已完成 #{item['id']}: {item['text']}")
    return 0


COMMANDS = {"add": cmd_add, "list": cmd_list, "done": cmd_done}


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    store = TodoStore(args.db)
    return COMMANDS[args.command](store, args)


if __name__ == "__main__":
    sys.exit(main())
