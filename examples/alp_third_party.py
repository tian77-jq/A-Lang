"""ALP 接入示例 · 第三方视角（零依赖：不 import alang，只用标准库）

这段代码模拟「别人家的智能体」——他们不想装我们的库、不想改自己的框架，
只用 60 行标准库把它包成一个 ALP 服务，A语言 就能直接压测/对比/评测它。

跑起来：
    python examples/alp_third_party.py
    # 另开一个终端自测：
    curl -s http://127.0.0.1:8765/manifest
    curl -s -X POST http://127.0.0.1:8765/eval \
         -H "Content-Type: application/json" \
         -d '{"question":"帮我比较 langgraph 和 llamaindex"}'

协议只要求两件事：
    GET  /manifest  -> {"protocol":"alp/1","name":...,"version":...,"capabilities":[...],"endpoint":...}
    POST /eval      -> 收 {"question","turns","session","trace_id"}，回 Answer 的 JSON
"""
from __future__ import annotations

import json
import re
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PROTOCOL = "alp/1"
NAME = "third-party-demo-agent"
VERSION = "0.1.0"
CAPABILITIES = ["qa", "intent-hint", "citations"]

BASE = "http://127.0.0.1:8765"


# --------------------------------------------------------------------------
# 1) 你自己的智能体：一个普通函数就够了（可换成任意框架的调用）
# --------------------------------------------------------------------------
def your_agent(question: str, turns: list[str] | None = None,
               session: str | None = None) -> dict:
    """返回 Answer 形状的 dict；只填你有的字段，其余留空即可。"""
    t0 = time.perf_counter()
    q = (question or "").strip()

    if not q:
        return {"text": "", "decision": "CLARIFY",
                "error": "empty question"}

    if re.search(r"(比较|对比|vs|versus)", q):
        action = "compare"
        text = "我可以对比两者的延迟与吞吐，需要你给出候选名单。"
    elif re.search(r"(压测|QPS|吞吐)", q):
        action = "press"
        text = "请给出目标 QPS 与题目集合，我来跑压力测试。"
    else:
        action = "answer"
        text = "已收到：%s" % q

    return {
        "text": text,
        "decision": "ANSWER",
        "intent": action,                       # 你的意图判定（可选）
        "citations": [],                         # 引用（可选）
        "tool_calls": [],                        # 工具调用轨迹（可选）
        "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
        "usage": {"input_tokens": len(q), "output_tokens": len(text)},
        "error": None,
    }


# --------------------------------------------------------------------------
# 2) 把智能体包成 ALP 服务（这段是「协议适配层」，写一次到处可用）
# --------------------------------------------------------------------------
class AlpHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _json(self, code: int, obj: dict) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/manifest":
            self._json(200, {"protocol": PROTOCOL, "name": NAME, "version": VERSION,
                             "capabilities": CAPABILITIES, "endpoint": BASE})
        else:
            self._json(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        if self.path != "/eval":
            self._json(404, {"error": "not found"})
            return
        n = int(self.headers.get("Content-Length") or 0)
        try:
            req = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
        except Exception as exc:  # noqa: BLE001
            self._json(200, {"text": "", "decision": "ERROR",
                             "error": "bad json: %s" % exc})
            return
        try:
            ans = your_agent(req.get("question", ""),
                             turns=req.get("turns"),
                             session=req.get("session"))
        except Exception as exc:  # noqa: BLE001
            # 关键：出错也要按协议回 ERROR，不要抛栈——评测方才知道是「你的错」
            ans = {"text": "", "decision": "ERROR",
                   "error": "%s: %s" % (type(exc).__name__, exc)}
        self._json(200, ans)

    def log_message(self, fmt: str, *args) -> None:  # 安静点
        pass


def main(host: str = "127.0.0.1", port: int = 8765) -> None:
    srv = ThreadingHTTPServer((host, port), AlpHandler)
    print("ALP 服务已启动：%s  （Ctrl+C 退出）" % BASE)
    print("  自测: curl -s %s/manifest" % BASE)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
