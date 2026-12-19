"""A语言 v0.3 冒烟自测：真实 PNG 二维码 + 令牌桶精确定速/并发护栏 + MCP SSE 解析。

覆盖本次新增三项能力，纯标准库 + qrcode：
  1. virtual_env.qr() —— serve 后产出真实 PNG（指向 base_url）
  2. press —— 令牌桶精确定速 + 非线程安全后端并发降级串行
  3. load("mcp://…") —— HTTP 端 text/event-stream 流式解析
"""
import json
import sys
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from alang import Answer, load, mock_agent, press, virtual_env  # noqa: E402
from alang.trace import tracer  # noqa: E402


def test_qr_png():
    agent = mock_agent()
    env = virtual_env(agent, "prod-like")
    base = env.serve()
    qr = env.qr()
    if qr.endswith(".png"):
        data = Path(qr).read_bytes()
        assert data[:8] == b"\x89PNG\r\n\x1a\n", "非 PNG 文件"
        assert len(data) > 100, "PNG 过小"
        assert env.qr_note == "", env.qr_note
        detail = "有效 PNG（%d bytes）" % len(data)
    else:
        # qrcode 是本仓库的可选依赖；未安装时应优雅降级为可读文本占位，不伪装成 PNG
        assert qr.endswith(".qr.txt"), qr
        text = Path(qr).read_text(encoding="utf-8")
        assert base in text, text
        assert "未安装 qrcode" in env.qr_note, env.qr_note
        detail = "文本占位（qrcode 未安装）"
    env.stop()
    print("[PASS] qr_png: %s，内容指向 %s" % (detail, base))


def test_ratelimit():
    agent = mock_agent()
    tracer.clear()
    rep = press(agent, ["q"] * 100, qps=100, duration=0.5, concurrency=1)
    assert rep.total == 50, rep.total
    assert 50 < rep.actual_qps < 250, rep.actual_qps
    print("[PASS] ratelimit: 目标 100 QPS，实际 %.1f QPS（n=%d）" % (rep.actual_qps, rep.total))


def test_guardrail():
    state = {"active": 0, "max_active": 0}
    lock = threading.Lock()

    def handler(q, turns=None, session=None):
        with lock:
            state["active"] += 1
            state["max_active"] = max(state["max_active"], state["active"])
        time.sleep(0.002)
        with lock:
            state["active"] -= 1
        return Answer(text=q, decision="ANSWER")

    # 非线程安全 → 降级串行，最大并发 = 1
    a = mock_agent(handler=handler, name="g", thread_safe=False)
    tracer.clear()
    press(a, ["a"] * 10, qps=1000, concurrency=8)
    assert state["max_active"] == 1, state
    # 线程安全 → 真并发，最大并发 > 1
    state["max_active"] = 0
    b = mock_agent(handler=handler, name="g2", thread_safe=True)
    tracer.clear()
    press(b, ["a"] * 10, qps=1000, concurrency=8)
    assert state["max_active"] > 1, state
    print("[PASS] guardrail: 非线程安全 max_active=1（串行），线程安全 max_active>1（并发）")


def test_sse():
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    TOOLS = [{"name": "ask", "description": "d", "inputSchema": {"type": "object"}}]

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            n = int(self.headers.get("Content-Length", 0))
            req = json.loads(self.rfile.read(n).decode("utf-8"))
            rid, method = req.get("id"), req.get("method")
            if method == "initialize":
                result = {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}},
                          "serverInfo": {"name": "sse-echo", "version": "1"}}
            elif method == "tools/list":
                result = {"tools": TOOLS}
            elif method == "tools/call":
                q = (req.get("params") or {}).get("arguments", {}).get("question", "")
                result = {"content": [{"type": "text", "text": "SSE回显：" + q}], "isError": False}
            else:
                result = {}
            payload = json.dumps({"jsonrpc": "2.0", "id": rid, "result": result})
            body = (": keep-alive\nevent: message\ndata: " + payload + "\n\n").encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    agent = load("mcp://127.0.0.1:%d" % srv.server_address[1], tool="ask")
    ans = agent("测试SSE")
    assert "SSE回显" in ans.text, ans.text
    agent.close()
    srv.shutdown()
    print("[PASS] sse: text/event-stream 响应（含注释行/event 字段）解析 OK")


if __name__ == "__main__":
    tracer.clear()
    test_qr_png()
    test_ratelimit()
    test_guardrail()
    test_sse()
    print("\n全部 4 项自测通过。")
