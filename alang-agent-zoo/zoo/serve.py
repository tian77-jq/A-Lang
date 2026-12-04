"""把一个动物园智能体起成 ALP 服务（POST /eval + GET /manifest）。

    python zoo/serve.py --id rule_cs --port 8801

单独起一个用它可以；起全部用 launcher.py。
"""
from __future__ import annotations

import argparse
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))   # 仓库根，import alang
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # 动物园根，import zoo

from alang.protocol import alp_serve  # noqa: E402
from zoo import build, entry  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="起一个动物园智能体（ALP 服务）")
    ap.add_argument("--id", required=True)
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--host", default="127.0.0.1")
    args = ap.parse_args(argv)

    row = entry(args.id)
    agent = build(args.id)
    srv = alp_serve(agent, host=args.host, port=args.port, name=row["name"],
                    version=row["version"], capabilities=row["tags"])
    print("%s -> %s (%s v%s)" % (args.id, srv.url, row["name"], row["version"]),
          flush=True)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        print("\n收到中断，关闭 %s" % args.id, flush=True)
    finally:
        srv.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
