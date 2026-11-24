from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .errors import ConfigError
from .loader import load_config
from .migrator import migrate_v1_to_v2
from .schema import validate_config


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="cfgkit")
    sub = parser.add_subparsers(dest="command", required=True)

    p_mig = sub.add_parser("migrate")
    p_mig.add_argument("input")
    p_mig.add_argument("output")

    p_val = sub.add_parser("validate")
    p_val.add_argument("input")

    args = parser.parse_args(argv)
    try:
        if args.command == "migrate":
            src = load_config(args.input)
            from_ver = src.get("schema_version", 1)
            migrated = migrate_v1_to_v2(src)
            out_path = Path(args.output)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(json.dumps(migrated, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            print(json.dumps({
                "status": "ok",
                "from_version": from_ver,
                "to_version": 2,
                "output": str(args.output),
            }))
            return 0
        if args.command == "validate":
            cfg = load_config(args.input)
            validated = validate_config(cfg)
            print(json.dumps({"status": "ok", "schema_version": validated.get("schema_version", 1)}))
            return 0
    except ConfigError as err:
        print(f"{err.code}: {err.message}", file=sys.stderr)
        return 2
    return 1


if __name__ == "__main__":
    sys.exit(main())
