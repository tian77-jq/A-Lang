"""smoke_v68 —— 公开数据包与零依赖 ALP 客户端。

把 Agent Zoo 的 36 个 ALP 智能体、11 套题 / 108 条问题、知识库与实测记录
打包为可下载 JSON；验证数据包与源 JSON 一致、无本机路径泄漏，并用纯标准库
客户端走一遍真实 GET /manifest + POST /eval。离线、零模型调用、不装依赖。
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ZOO = ROOT / "alang-agent-zoo"
BUNDLE = ZOO / "open-data" / "alang-open-data-v1.json"
MANIFEST = ZOO / "open-data" / "manifest.json"

PASS = 0


def ok(name: str, cond: bool, detail: str = "") -> None:
    global PASS
    assert cond, "%s 失败 %s" % (name, detail)
    PASS += 1
    print("[OK] " + name)


def main() -> int:
    print("== 1. 公开数据包与源 JSON 一致 ==")
    check = subprocess.run(
        [sys.executable, str(ZOO / "export_open_data.py"), "--check"],
        cwd=str(ROOT), capture_output=True, text=True, timeout=60,
        encoding="utf-8", errors="replace",
    )
    ok("export_open_data --check 通过", check.returncode == 0,
       (check.stdout + check.stderr)[-600:])

    raw = BUNDLE.read_bytes()
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    bundle = json.loads(raw.decode("utf-8"))
    ok("bundle sha256 与 manifest 一致",
       manifest["sha256"] == hashlib.sha256(raw).hexdigest())
    ok("bundle 字节数与 manifest 一致", manifest["bytes"] == len(raw))
    counts = bundle["counts"]
    ok("36 个智能体 / 11 套题 / 108 条问题",
       counts["agents"] == 36 and counts["suites"] == 11
       and counts["questions"] == 108,
       str(counts))
    ok("知识库 11 条 / 多轮 3 条 / 公开迎合 10 条",
       counts["kb_docs"] == 11 and counts["multiturn_cases"] == 3
       and counts["public_sycophancy_cases"] == 10,
       str(counts))
    ids = {a["id"] for a in bundle["agents"]}
    ports = {a["port"] for a in bundle["agents"]}
    ok("智能体 id 与端口均唯一", len(ids) == 36 and len(ports) == 36)
    text = raw.decode("utf-8")
    ok("bundle 不含本机绝对路径或 runtime 台账",
       all(x not in text for x in ("D:\\\\", "C:\\\\", "/Users/", "runtime/", "pids.json")))
    ok("协议声明为 alp/1", bundle["protocol"]["version"] == "alp/1")
    ok("引入数据保留 Apache-2.0 来源说明",
       bundle["imported"]["license"] == "Apache-2.0"
       and "Apache-2.0" in bundle["imported"]["provenance"]
       and "llm-reliability-evals" in bundle["imported"]["provenance"])

    print("== 2. 零依赖 ALP 客户端真实调用 ==")
    demo = subprocess.run(
        [sys.executable, str(ZOO / "open-data" / "quickstart_client.py")],
        cwd=str(ZOO), capture_output=True, text=True, timeout=60,
        encoding="utf-8", errors="replace",
    )
    ok("quickstart_client 退出码 0", demo.returncode == 0,
       (demo.stdout + demo.stderr)[-600:])
    payload = json.loads(demo.stdout)
    ok("GET /manifest 返回 alp/1 和规则客服",
       payload["manifest"]["protocol"] == "alp/1"
       and payload["manifest"]["name"] == "规则客服")
    ok("POST /eval 返回 ANSWER 且引用 doc#xixia",
       payload["answer"]["decision"] == "ANSWER"
       and "doc#xixia" in payload["answer"]["citations"]
       and "西夏陵" in payload["answer"]["text"])

    print(f"smoke_v68: {PASS} checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())