#!/usr/bin/env python3
"""零依赖 ALP 客户端示例：启动动物园 1 个智能体，调用 /manifest 与 /eval。

只用 Python 标准库；不需要 pip install，不需要 API Key，也不访问外网。
    python open-data/quickstart_client.py
    python open-data/quickstart_client.py --id hallucinator
"""
from __future__ import annotations

import argparse
import json
import os
import queue
import re
import subprocess
import sys
import threading
import urllib.request
from pathlib import Path

ZOO_ROOT = Path(__file__).resolve().parents[1]
URL_RE = re.compile(r"https?://127\.0\.0\.1:\d+")


def _read_url(proc: subprocess.Popen) -> str:
    q: queue.Queue[str] = queue.Queue()

    def reader() -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            q.put(line.rstrip())
        q.put("")

    threading.Thread(target=reader, daemon=True).start()
    lines = []
    for _ in range(200):
        try:
            line = q.get(timeout=0.1)
        except queue.Empty:
            if proc.poll() is not None:
                break
            continue
        if not line:
            break
        lines.append(line)
        m = URL_RE.search(line)
        if m:
            return m.group(0)
    raise RuntimeError("zoo/serve.py 未打印地址；输出：\n" + "\n".join(lines[-20:]))


def _http_json(url: str, payload: dict | None = None, timeout: float = 10.0) -> dict:
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"
    req = urllib.request.Request(url, data=data, headers=headers,
                                 method="POST" if payload is not None else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.load(resp)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="ALP 最小客户端演示")
    ap.add_argument("--id", default="rule_cs", help="registry.json 中的智能体 id")
    ap.add_argument("--question", default="西夏陵位于哪个城市？")
    args = ap.parse_args(argv)

    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    proc = subprocess.Popen(
        [sys.executable, str(ZOO_ROOT / "zoo" / "serve.py"),
         "--id", args.id, "--port", "0"],
        cwd=str(ZOO_ROOT), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", env=env,
    )
    try:
        base = _read_url(proc)
        manifest = _http_json(base + "/manifest")
        question = args.question
        payload = {"question": question, "turns": [question]}
        ans = _http_json(base + "/eval", payload)
        summary = {
            "endpoint": base,
            "manifest": {k: manifest.get(k) for k in ("protocol", "name", "version", "capabilities")},
            "answer": {k: ans.get(k) for k in ("decision", "intent", "text", "citations", "latency_ms")},
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0 if ans.get("decision") == "ANSWER" and not ans.get("error") else 1
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


if __name__ == "__main__":
    raise SystemExit(main())