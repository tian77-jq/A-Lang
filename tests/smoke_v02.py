"""A语言 v0.2 冒烟自测：serve() HTTP 沙箱 + 排错诊断 + MCP 后端。

覆盖本次新增三项能力，纯标准库、可脱离评测中心运行：
  1. virtual_env.serve() —— 本地 HTTP 沙箱 + 扫码命中（/health /ask）
  2. diagnose()          —— trace → 诊断（本地启发式规则）
  3. load("mcp+stdio://...") / dict 配置 —— MCP 后端端到端
"""
import json
import os
import sys
import urllib.request
from pathlib import Path

os.environ.setdefault("ALANG_LOCAL_ONLY", "1")  # 测试确定性：不依赖真实网络/云端

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from alang import mock_agent, virtual_env, diagnose  # noqa: E402
from alang.trace import Span, tracer  # noqa: E402
from alang import load  # noqa: E402


def test_serve():
    agent = mock_agent()
    env = virtual_env(agent, "prod-like")
    base = env.serve()
    with urllib.request.urlopen(base + "/health") as r:
        data = json.loads(r.read().decode("utf-8"))
    assert data["ok"] is True and data["agent"] == "mock", data
    req = urllib.request.Request(
        base + "/ask", data=json.dumps({"question": "你好"}).encode("utf-8"),
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req) as r:
        data = json.loads(r.read().decode("utf-8"))
    assert data["decision"] == "ANSWER", data
    env.stop()
    print("[PASS] serve(): %s /health 与 /ask 正常" % base)


def test_diagnose():
    sp = Span(trace_id="t1", span_id="s1", parent_id=None, name="agent.ask",
              kind="TURN", start_ns=0, end_ns=1000,
              attributes={"error": "schema validation failed: missing field"},
              status={"code": "ERROR", "message": "schema validation failed: missing field"})
    # 隔离环境：临时清 key + 隔离 config，保证本测试确定性地走本地启发式
    # （与外部是否有 key / 是否已 configure 无关）
    from unittest import mock
    import alang.config as cfg
    saved = {k: os.environ.pop(k) for k in
             ("DEEPSEEK_API_KEY", "ALANG_DIAGNOSE_API_KEY", "ALANG_DIAGNOSE_BASE_URL")
             if k in os.environ}
    try:
        with mock.patch.object(cfg, "load_config", return_value={}):
            d = diagnose(spans=[sp.to_dict()])
    finally:
        os.environ.update(saved)
    assert d.category == "TOOL", d.category
    assert d.span_id == "s1", d.span_id
    assert d.source in ("heuristic", "heuristic(fallback)"), d.source
    print("[PASS] diagnose(): category=%s span=%s source=%s" % (d.category, d.span_id, d.source))


def test_mcp():
    server = str(ROOT / "examples" / "mcp_echo_server.py")
    agent = load({"transport": "stdio", "command": sys.executable,
                  "args": [server]}, tool="echo")
    ans = agent("宁夏三日游怎么安排")
    assert "MCP回显" in ans.text and "宁夏" in ans.text, ans.text
    assert agent.health()["n_tools"] == 1
    agent.close()
    print("[PASS] mcp: load(stdio) → echo 工具回显 OK, tools=%d" % agent.health()["n_tools"])


def test_http_mcp():
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    TOOLS = [{"name": "ask", "description": "演示", "inputSchema": {"type": "object"}}]

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            n = int(self.headers.get("Content-Length", 0))
            req = json.loads(self.rfile.read(n).decode("utf-8"))
            rid, method = req.get("id"), req.get("method")
            if method == "initialize":
                result = {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}},
                          "serverInfo": {"name": "http-echo", "version": "1"}}
            elif method == "tools/list":
                result = {"tools": TOOLS}
            elif method == "tools/call":
                q = (req.get("params") or {}).get("arguments", {}).get("question", "")
                result = {"content": [{"type": "text", "text": "HTTP回显：" + q}], "isError": False}
            else:
                result = {}
            body = json.dumps({"jsonrpc": "2.0", "id": rid, "result": result}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    agent = load("mcp://127.0.0.1:%d" % srv.server_address[1], tool="ask")
    ans = agent("测试HTTP")
    assert "HTTP回显" in ans.text, ans.text
    agent.close()
    srv.shutdown()
    print("[PASS] http_mcp: mcp://host:port → ask 工具回显 OK")


def test_press_diagnose():
    from alang import Answer, press
    def bad(q, turns=None, session=None, **kw):
        return Answer(text="", decision="ERROR", error="connection refused to tool endpoint")
    agent = mock_agent(handler=bad, name="bad_agent")
    tracer.clear()
    rep = press(agent, ["a", "b", "c"], qps=100, diagnose=True)
    assert rep.diagnosis is not None and rep.diagnosis.category == "TOOL", rep.diagnosis
    assert "排错诊断" in rep.to_markdown()
    print("[PASS] press_diagnose: %s / source=%s → 已回填 PressReport" % (
        rep.diagnosis.category, rep.diagnosis.source))


if __name__ == "__main__":
    tracer.clear()
    test_serve()
    test_diagnose()
    test_mcp()
    test_http_mcp()
    test_press_diagnose()
    print("\n全部 5 项自测通过。")
