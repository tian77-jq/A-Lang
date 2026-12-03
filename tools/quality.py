#!/usr/bin/env python
"""兼容入口：实际实现已内置到 alang.quality（ 命令同源）。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from alang.quality import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
