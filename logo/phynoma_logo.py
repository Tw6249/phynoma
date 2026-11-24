"""Phynoma 品牌 Logo 生成入口（转发至 scripts/generate_logo.py）。

参数与配色统一记录在 logo/brand.config.json，修改后运行：
    python logo/phynoma_logo.py
或：
    python scripts/generate_logo.py
"""
from __future__ import annotations

import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from generate_logo import main  # noqa: E402

if __name__ == "__main__":
    main()
