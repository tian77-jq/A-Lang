"""动物园启动器：把 20 个智能体各自起成 ALP 服务，并给出 pid 台账。

    python launcher.py start            # 起全部（已在跑的端口自动跳过）
    python launcher.py start --only rule_cs,hallucinator
    python launcher.py status           # 逐个 /manifest 探活
    python launcher.py stop             # 按台账关掉，不误杀别人

为什么不用线程内联？因为排行榜要走真实的 HTTP 协议入口，
「同题、同限速、同协议」这三件事必须在链路上真的成立。
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ZOO_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ZOO_ROOT.parent))
sys.path.insert(0, str(ZOO_ROOT))

from zoo import registry  # noqa: E402

RUNTIME = ZOO_ROOT / "runtime"
LOGS = RUNTIME / "logs"
PIDS = RUNTIME / "pids.json"


def _manifest(port: int, timeout: float = 1.5) -> dict | None:
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/manifest" % port,
                                    timeout=timeout) as r:
            return json.load(r)
    except (urllib.error.URLError, OSError, ValueError):
        return None


def _wait_up(port: int, timeout: float = 15.0) -> dict | None:
    t0 = time.time()
    while time.time() - t0 < timeout:
        mf = _manifest(port)
        if mf:
            return mf
        time.sleep(0.15)
    return None


def _load_pids() -> dict[str, int]:
    if PIDS.exists():
        return json.loads(PIDS.read_text(encoding="utf-8"))
    return {}


def _save_pids(pids: dict[str, int]) -> None:
    RUNTIME.mkdir(parents=True, exist_ok=True)
    PIDS.write_text(json.dumps(pids, ensure_ascii=False, indent=2), encoding="utf-8")


def cmd_start(args: argparse.Namespace) -> int:
    only = {x.strip() for x in (args.only or "").split(",") if x.strip()}
    rows = [r for r in registry() if not only or r["id"] in only]
    unknown = only - {r["id"] for r in rows}
    if unknown:
        print("未知 id：%s" % ", ".join(sorted(unknown)))
        return 2

    LOGS.mkdir(parents=True, exist_ok=True)
    pids = _load_pids()
    started, skipped, failed = 0, 0, []
    for row in rows:
        port = int(row["port"])
        if _manifest(port, timeout=0.6):
            skipped += 1
            pids.setdefault(row["id"], -1)
            continue
        log = open(LOGS / ("%s.log" % row["id"]), "wb")
        proc = subprocess.Popen(
            [sys.executable, str(ZOO_ROOT / "zoo" / "serve.py"),
             "--id", row["id"], "--port", str(port)],
            stdout=log, stderr=subprocess.STDOUT, cwd=str(ZOO_ROOT),
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
        mf = _wait_up(port)
        if mf is None:
            failed.append(row["id"])
            proc.terminate()
            continue
        pids[row["id"]] = proc.pid
        started += 1
        print("  ✓ %-16s :%d  %s" % (row["id"], port, mf.get("name")))
    _save_pids(pids)
    print("起服务：新起 %d / 已在跑 %d / 失败 %d" % (started, skipped, len(failed)))
    if failed:
        print("失败：%s（看 runtime/logs/*.log）" % ", ".join(failed))
        return 1
    return 0


def cmd_stop(_: argparse.Namespace) -> int:
    pids = _load_pids()
    killed = 0
    for agent_id, pid in pids.items():
        if pid <= 0:
            continue
        try:
            os.kill(pid, signal.SIGTERM)
            killed += 1
        except (OSError, SystemError) as exc:
            print("  跳过 %s（pid=%d）：%s" % (agent_id, pid, exc))
    _save_pids({})
    print("已停止 %d 个进程" % killed)
    return 0


def cmd_status(_: argparse.Namespace) -> int:
    rows = registry()
    up = 0
    print("%-16s %-6s %-8s %s" % ("id", "port", "状态", "名称"))
    for row in rows:
        mf = _manifest(int(row["port"]), timeout=0.8)
        if mf:
            up += 1
            print("%-16s %-6d %-8s %s v%s" % (row["id"], row["port"], "UP",
                                              mf.get("name"), mf.get("version")))
        else:
            print("%-16s %-6d %-8s %s" % (row["id"], row["port"], "DOWN", row["name"]))
    print("\n在线 %d / %d" % (up, len(rows)))
    return 0 if up == len(rows) else 1


def cmd_list(_: argparse.Namespace) -> int:
    print("%-16s %-18s %-14s %-6s %s" % ("id", "名称", "家族", "端口", "预期行为"))
    for row in registry():
        print("%-16s %-18s %-14s %-6d %s"
              % (row["id"], row["name"], row["family"], row["port"], row["expectation"]))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="动物园启动器")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("start")
    p.add_argument("--only", default="")
    sub.add_parser("stop")
    sub.add_parser("status")
    sub.add_parser("list")
    args = ap.parse_args(argv)
    cmd = args.cmd or "start"
    if cmd == "start":
        return cmd_start(args)
    if cmd == "stop":
        return cmd_stop(args)
    if cmd == "status":
        return cmd_status(args)
    return cmd_list(args)


if __name__ == "__main__":
    sys.exit(main())
