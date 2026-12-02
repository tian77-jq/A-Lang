"""A语言智能体评测协议（ALP）—— 自创协议：第三方智能体「封装一次，即可直接接入评测」。

设计动机（对齐 docs/A_LANG_VISION.md）：
- 第三方开发智能体时，不想被绑定到任何评测框架。A语言 提供一套极简 JSON 协议，
  他们把智能体包装成「ALP 服务」后，A语言 就能直接 press / compare / eval_suite，
  无需改他们的代码、无需 import 我们的库。
- 协议即「编码/符号约定」：把异构智能体（HTTP 服务、本地进程、云端 Agent）统一
  归一成 A语言 的 Answer，评测算子只认 Answer。

协议 v1（alp/1）—— 纯 JSON、纯标准库：
- 传输：HTTP POST /eval（请求/响应均 JSON），GET /manifest 自描述。
- 请求：{"question": str, "turns": [str], "session": str|null, "trace_id": str}
- 响应：与 Answer 对齐的 JSON：
      {"text","decision","intent","blocked","citations","tool_calls",
       "latency_ms","usage","error"}
- 清单：{"protocol":"alp/1","name","version","capabilities":[...],"endpoint":str}

服务端（第三方用）：`alp_serve(agent, port=...)` 起一个标准库 HTTP 服务。
客户端（A语言用）：`load_agent("http://127.0.0.1:PORT")` 得到一个 Agent，喂给任意算子。
"""
from __future__ import annotations

import json
import threading
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable
from wsgiref.simple_server import WSGIRequestHandler, make_server

ALP_VERSION = "alp/1"

# Answer → JSON 的字段白名单（协议响应只透传这些，避免泄漏后端内部 raw）
_ANSWER_FIELDS = ("text", "decision", "intent", "blocked", "citations",
                  "tool_calls", "latency_ms", "usage", "error")


# --------------------------------------------------------------------------
# 归一化：Answer <-> JSON（协议「编码/符号」层）
# --------------------------------------------------------------------------
def answer_to_dict(ans: Any) -> dict[str, Any]:
    """把 Answer（或 dict/str）归一成协议响应的 JSON dict。"""
    if isinstance(ans, dict):
        d = ans
    elif hasattr(ans, "__dict__"):
        d = vars(ans)
    elif isinstance(ans, str):
        return {"text": ans, "decision": "ANSWER"}
    else:
        d = {"text": str(ans), "decision": "ANSWER"}
    return {k: d.get(k) for k in _ANSWER_FIELDS if k in d}


def dict_to_answer(d: dict[str, Any]) -> Any:
    """把协议响应的 JSON dict 归一成 A语言 Answer（惰性导入，避免循环）。"""
    from .agent import Answer
    keys = Answer.__dataclass_fields__.keys()
    return Answer(**{k: v for k, v in d.items() if k in keys})


def build_manifest(name: str, version: str, *,
                   capabilities: list[str] | None = None,
                   endpoint: str | None = None) -> dict[str, Any]:
    """构造 ALP 清单（第三方自描述：我是谁、能做什么、在哪）。"""
    return {
        "protocol": ALP_VERSION,
        "name": name,
        "version": version,
        "capabilities": capabilities or [],
        "endpoint": endpoint,
    }


# --------------------------------------------------------------------------
# 服务端：把任意智能体包装成 ALP 服务（第三方用）
# --------------------------------------------------------------------------
class _QuietHandler(WSGIRequestHandler):
    """不往 stderr 打访问日志（接入方的控制台保持干净）。"""

    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
        pass


def alp_serve(agent: Callable[..., Any], *, host: str = "127.0.0.1", port: int = 0,
              name: str | None = None, version: str | None = None,
              capabilities: list[str] | None = None,
              start: bool = True, quiet: bool = True) -> "AlpServer":
    """把智能体包装成 ALP 服务，返回 AlpServer（可 .shutdown()）。

    - agent: callable(question, turns=..., session=...) -> Answer|dict|str
    - port=0 表示由系统分配空闲端口，用 server.port 读取。
    - 纯标准库 http.server，无需任何 Web 框架。
    - quiet=True 时不打印访问日志（调试协议时可置 False）。
    """
    srv = AlpServer(agent, host=host, port=port, name=name, version=version,
                    capabilities=capabilities, quiet=quiet)
    if start:
        srv.start()
    return srv


@dataclass
class AlpServer:
    agent: Callable[..., Any]
    host: str = "127.0.0.1"
    port: int = 0
    name: str | None = None
    version: str | None = None
    capabilities: list[str] = field(default_factory=list)
    quiet: bool = True
    _httpd: Any = None
    _thread: threading.Thread | None = None

    @property
    def url(self) -> str:
        return "http://%s:%s" % (self.host, self.port)

    @property
    def manifest(self) -> dict[str, Any]:
        return build_manifest(self.name or "alp-agent",
                              self.version or "0.0.0",
                              capabilities=self.capabilities,
                              endpoint=self.url)

    def _handle(self, environ: dict[str, Any], start_response: Any) -> list[bytes]:
        # 极简 WSGI 风格 handler，复用标准库 http.server
        from urllib.parse import parse_qs
        path = environ.get("PATH_INFO", "/")
        method = environ.get("REQUEST_METHOD", "GET")

        if method == "GET" and path == "/manifest":
            body = json.dumps(self.manifest, ensure_ascii=False).encode("utf-8")
            start_response("200 OK", [("Content-Type", "application/json")])
            return [body]

        if method == "POST" and path == "/eval":
            length = int(environ.get("CONTENT_LENGTH") or 0)
            raw = environ["wsgi.input"].read(length) if length else b"{}"
            req = json.loads(raw.decode("utf-8") or "{}")
            question = req.get("question") or ""
            turns = req.get("turns") or [question]
            session = req.get("session")
            try:
                ans = self.agent(question, turns=turns, session=session)
            except Exception as exc:  # noqa: BLE001
                ans = {"text": "", "decision": "ERROR",
                       "error": "%s: %s" % (type(exc).__name__, exc)}
            body = json.dumps(answer_to_dict(ans), ensure_ascii=False).encode("utf-8")
            start_response("200 OK", [("Content-Type", "application/json")])
            return [body]

        start_response("404 Not Found", [("Content-Type", "application/json")])
        return [json.dumps({"error": "not found"}).encode("utf-8")]

    def start(self) -> "AlpServer":
        if self._thread is not None:
            return self
        self._httpd = make_server(self.host, self.port, self._handle,
                                  handler_class=_QuietHandler if self.quiet
                                  else WSGIRequestHandler)
        self.port = self._httpd.server_address[1]
        self._thread = threading.Thread(target=self._httpd.serve_forever,
                                        daemon=True)
        self._thread.start()
        return self

    def shutdown(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
            self._thread = None


# --------------------------------------------------------------------------
# 客户端：把 ALP 服务加载成 A语言 Agent（A语言用）
# --------------------------------------------------------------------------
def load_agent(endpoint: str, *, name: str | None = None, timeout: float = 30.0) -> Any:
    """把 ALP 服务加载成 A语言 Agent，可直接喂给 press / compare / eval_suite。

    - endpoint: 形如 "http://127.0.0.1:PORT"（协议端点；会自动补 /eval）。
    - 返回的 Agent 走 HTTP POST /eval，响应归一成 Answer（含 latency/usage/error）。
    """
    from .agent import Agent, Answer

    base = endpoint.rstrip("/")
    url = base + "/eval"

    def backend(question: str, turns: list[str] | None = None,
                session: str | None = None, **kw: Any) -> Answer:
        body = json.dumps({
            "question": question,
            "turns": turns or [question],
            "session": session,
            "trace_id": kw.get("trace_id"),
        }).encode("utf-8")
        req = urllib.request.Request(url, data=body, headers={
            "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
        return dict_to_answer(data)

    resolved_name = name or _manifest_name(base, timeout)
    return Agent(backend, name=resolved_name, version=ALP_VERSION, thread_safe=True)


def _manifest_name(base: str, timeout: float) -> str:
    """从 /manifest 取名字；取不到就用端点地址兜底。"""
    try:
        with urllib.request.urlopen(base + "/manifest", timeout=min(timeout, 5.0)) as r:
            data = json.loads(r.read().decode("utf-8"))
        return str(data.get("name") or "alp-agent")
    except Exception:  # noqa: BLE001
        return "alp-agent@" + base
