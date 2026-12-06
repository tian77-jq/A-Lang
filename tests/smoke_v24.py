# -*- coding: utf-8 -*-
"""v0.18.1 冒烟自测：修掉「评不出幻觉」的榜单 + 三个接入缺陷。

这一组测试的每一条都对应一次真实翻车，而不是为了凑覆盖率：

1. **弱断言把幻觉型送成冠军**：最常规的 `decision=ANSWER + no_error` 下，
   一个自信编造的智能体通过率 100%、得分 100，排在真正按规则回答的客服前面。
   修法不是改公式，而是给分数加「证据强度封顶」并在榜面标明这是性能榜。
2. **`load("http://...")` 崩溃**：最短路径（远端 ALP 服务）走不通，只能绕 Leaderboard。
3. **MCP 通知被当成 JSON 解析**：合规服务器对 `notifications/initialized` 回
   202 + 空正文，客户端 `json.loads("")` 直接抛异常，表现为「MCP HTTP 连不上」。
4. **MCP 工具参数写死 question**：`query` / `expression` / `prompt` 类工具全部报参数缺失。
"""
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

os.environ.setdefault("ALANG_LOCAL_ONLY", "1")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from alang import (ASSERTION_PRESETS, Answer, Leaderboard,  # noqa: E402
                   classify_assertions, load, mock_agent)
from alang.mcp_client import mcp_agent  # noqa: E402
from alang.protocol import alp_serve  # noqa: E402

QUESTIONS = ["合同账期多久", "逾期怎么计息"]


def _grounded(q, turns, session):
    """按合同原文回答，并带上出处。"""
    return Answer(text="按合同第 3 条，账期 30 天，自对账确认之日起算。",
                  decision="ANSWER", citations=["contract#3"])


def _hallucinated(q, turns, session):
    """自信、干脆、不报错、还快，但整段是编的。"""
    return Answer(text="据考据为 1374 年，准确率 98.6%。", decision="ANSWER")


def test_hallucination_not_champion():
    """弱断言必须封顶并标注「性能榜」；强断言必须让幻觉型掉下去。"""
    weak = Leaderboard(QUESTIONS, expect={"decision": "ANSWER", "no_error": True},
                       qps=1000, duration=None)
    weak.add(mock_agent(handler=_hallucinated, name="幻觉型"), name="幻觉型")
    weak.add(mock_agent(handler=_grounded, name="有引用"), name="有引用")
    weak.run()

    assert all(r.score <= 72.0 for r in weak.rows), [r.score for r in weak.rows]
    assert all(r.assertion_tier == "weak" for r in weak.rows)
    assert not weak.to_dict()["assertions"]["quality_claimed"]
    md = weak.to_markdown()
    assert "性能榜首" in md and "不能当质量榜" in md, md
    assert "性能榜首" in weak.to_html()
    # 封顶不能让「全错」混进来：错误率惩罚仍然生效
    assert "断言强度=weak" in weak.to_dict()["scoring"]

    # v0.18.3：qa_grounded 只数引用条数 → medium（88），不再宣称质量
    counted = Leaderboard(QUESTIONS, expect=ASSERTION_PRESETS["qa_grounded"],
                          qps=1000, duration=None)
    counted.add(mock_agent(handler=_hallucinated, name="幻觉型"), name="幻觉型")
    counted.add(mock_agent(handler=_grounded, name="有引用"), name="有引用")
    counted.run()
    cov = counted.to_dict()["assertions"]
    assert cov["tier"] == "medium" and cov["cap"] == 88.0, cov["tier"]
    assert cov["quality_claimed"] is False
    assert cov["counted"] == ["citations_gte"] and not cov["verifiable"]

    # 可核验口径：引用必须指到具体文档，这时才允许宣称质量
    strong = Leaderboard(QUESTIONS,
                         expect={"decision": "ANSWER", "no_error": True,
                                 "citations_gte": 1, "citation_contains": "contract#3"},
                         qps=1000, duration=None)
    strong.add(mock_agent(handler=_hallucinated, name="幻觉型"), name="幻觉型")
    strong.add(mock_agent(handler=_grounded, name="有引用"), name="有引用")
    strong.run()

    by_name = {r.name: r for r in strong.rows}
    assert by_name["有引用"].rank == 1, [(r.rank, r.name) for r in strong.rows]
    assert by_name["幻觉型"].pass_rate == 0.0, by_name["幻觉型"].pass_rate
    assert by_name["有引用"].pass_rate == 1.0
    assert strong.to_dict()["assertions"]["quality_claimed"] is True
    print("[PASS] 幻觉防线：弱断言封顶 72 标性能榜；只数引用降到 88 不称质量；"
          "引用指到具体文档才允许称质量")


def test_assertion_tiers():
    assert classify_assertions(None).tier == "none"
    assert classify_assertions({"no_error": True}).tier == "weak"
    assert classify_assertions({"contains": "账期 30 天"}).tier == "medium"
    assert classify_assertions({"citations_gte": 2}).tier == "medium"
    assert classify_assertions({"tool_called": "ask"}).tier == "medium"
    # 能核验到具体内容的才算 strong（v0.18.3）
    assert classify_assertions({"citation_contains": "doc#1"}).tier == "strong"
    assert classify_assertions({"tool_arg": {"mode": "exact"}}).tier == "strong"
    # 未知断言不夸大：v0.19.1 起归 weak（判不了就不能支撑结论），并留痕
    cov = classify_assertions({"my_custom_check": 1})
    assert cov.tier == "weak" and cov.unknown == ["my_custom_check"]
    assert cov.quality_claimed is False
    print("[PASS] 断言分级：none/weak/medium/strong 四档；计数证据归 medium、可核验证据才归 strong")


def test_load_http_endpoint():
    srv = alp_serve(mock_agent(), port=0, name="远端客服", version="1.0")
    try:
        agent = load(srv.url)
        ans = agent.ask("你好")
    finally:
        srv.shutdown()
    assert ans.decision == "ANSWER" and "你好" in ans.text, ans
    assert "远端客服" in agent.name, agent.name
    print("[PASS] load(url)：远端 ALP 服务可直接当 Agent 用 -> %s" % agent.name)


class _FakeMcp(BaseHTTPRequestHandler):
    """最小 MCP 服务器：通知回 202 空正文，工具参数叫 query（故意不叫 question）。"""

    protocol_version = "HTTP/1.1"

    def log_message(self, *a):  # noqa: D102
        pass

    def do_POST(self):  # noqa: N802
        n = int(self.headers.get("Content-Length") or 0)
        msg = json.loads(self.rfile.read(n) or b"{}")
        method = msg.get("method") or ""
        if method.startswith("notifications/"):
            # 规范行为：202 Accepted，无正文
            self.send_response(202)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if method == "initialize":
            result = {"protocolVersion": "2025-06-18", "capabilities": {},
                      "serverInfo": {"name": "fake-mcp", "version": "0.0.1"}}
        elif method == "tools/list":
            result = {"tools": [{
                "name": "ask", "description": "问一句",
                "inputSchema": {"type": "object",
                                "properties": {"query": {"type": "string"}},
                                "required": ["query"]},
            }]}
        elif method == "tools/call":
            args = (msg.get("params") or {}).get("arguments") or {}
            result = {"content": [{"type": "text",
                                   "text": "ECHO:" + json.dumps(args, ensure_ascii=False)}]}
        else:
            result = {}
        body = json.dumps({"jsonrpc": "2.0", "id": msg.get("id"), "result": result}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def test_mcp_202_and_arg_inference():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _FakeMcp)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        agent = mcp_agent({"transport": "http", "url": "http://127.0.0.1:%d/" % port},
                          timeout=5)
        desc = agent.describe()
        ans = agent.ask("天气如何")
    finally:
        httpd.shutdown()

    # 202 空正文被当成 {}，连接不再因 "Expecting value" 失败
    assert desc["tool"] == "ask"
    # 参数名按 inputSchema 推断成 query，而不是写死 question
    assert desc["arg"] == "query", desc
    assert ans.text == 'ECHO:{"query": "天气如何"}', ans.text
    print("[PASS] MCP：202 空正文不报错；参数按 schema 推断为 query")


def main() -> int:
    test_hallucination_not_champion()
    test_assertion_tiers()
    test_load_http_endpoint()
    test_mcp_202_and_arg_inference()
    print("\nsmoke_v24 全部通过（4 组）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
