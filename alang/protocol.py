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
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable
from socketserver import ThreadingMixIn
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

ALP_VERSION = "alp/1"

#: 错误分类（写进响应的 error_kind，供压测/CI 区分「请求坏了」与「后端答错了」）。
#: 没有这个字段时，连不上、请求写错、模型答错在指标上长得一模一样，
#: CI 只能看到「0% 通过」，无法判断该修客户端还是修被测对象。
ERR_BAD_REQUEST = "bad_request"      # 请求本身不合法（缺字段/非 JSON）
ERR_BACKEND = "backend_error"        # 后端抛异常
ERR_MISSING_FIELD = "missing_field"  # 必填字段缺失
ERR_TOO_LARGE = "payload_too_large"  # 请求体超过服务端上限

#: 错误分类 → HTTP 状态码。语义修了、传输层没修，等于没修：
#: 0.19.2 已经能回 error_kind，但状态码仍是 200，HTTP 客户端、网关、CI 的重试
#: 与熔断全按「成功」处理，`curl -f` 也不会失败。
_STATUS_BY_KIND = {
    ERR_BAD_REQUEST: 400,
    ERR_MISSING_FIELD: 400,
    ERR_TOO_LARGE: 413,
    ERR_BACKEND: 502,        # 我们自己是网关，失败发生在上游智能体
}

# Answer → JSON 的字段白名单（协议响应只透传这些，避免泄漏后端内部 raw）
_ANSWER_FIELDS = ("text", "decision", "intent", "blocked", "citations",
                  "tool_calls", "latency_ms", "usage", "error", "error_kind")


def error_response(kind: str, message: str) -> dict[str, Any]:
    """协议层的结构化失败：一律 decision=ERROR，绝不伪装成 ANSWER。"""
    return {"text": "", "decision": "ERROR", "error": message,
            "error_kind": kind}


# --------------------------------------------------------------------------
# 归一化：Answer <-> JSON（协议「编码/符号」层）
# --------------------------------------------------------------------------
def _json_safe(value: Any) -> Any:
    """把 dataclass（如 ToolCall）/容器递归转成 JSON 可序列化值。

    协议边界必须吞得下自己的类型：Agent 用 alang.ToolCall 填 tool_calls 时，
    不能到 json.dumps 才抛 500。
    """
    if hasattr(value, "__dataclass_fields__"):
        return {f: _json_safe(getattr(value, f)) for f in value.__dataclass_fields__}
    if isinstance(value, dict):
        return {k: _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    return value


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
    return {k: _json_safe(d.get(k)) for k in _ANSWER_FIELDS if k in d}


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


class _ThreadingWSGIServer(ThreadingMixIn, WSGIServer):
    """并发 WSGIServer。

    标准库 make_server 默认是串行 server：一个请求处理完才接下一个。实测 50 并发
    墙钟 2.3s、P95 1.5s，而文档却让用户 `--qps 50` 打它——量出来的「服务端慢」
    其实是被评测工具自己的服务端串行化造出来的假象。这里改成每连接一线程。
    """
    daemon_threads = True
    allow_reuse_address = True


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
    max_body_bytes: int = 8 * 1024 * 1024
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
            if length > self.max_body_bytes:
                # 不读 body 直接拒：读下去只是让发送方白占服务端内存
                return self._reply(start_response, error_response(
                    ERR_TOO_LARGE, "payload too large: %d > %d bytes"
                    % (length, self.max_body_bytes)))
            raw = environ["wsgi.input"].read(length) if length else b""
            try:
                req = json.loads(raw.decode("utf-8") or "{}")
            except (json.JSONDecodeError, UnicodeDecodeError) as exc:
                # 坏请求不抛 500，而是 400 + decision=ERROR + error_kind：
                # 结构化的失败比「连接被重置」更好排查，但状态码也必须合规，
                # 否则网关/重试策略/`curl -f` 都把它当成功。
                return self._reply(start_response, error_response(
                    ERR_BAD_REQUEST, "bad request: %s" % exc))
            if not isinstance(req, dict):
                return self._reply(start_response, error_response(
                    ERR_BAD_REQUEST, "bad request: body must be an object"))
            question = req.get("question")
            if not isinstance(question, str) or not question.strip():
                # 旧实现 `req.get("question") or ""` 会让空 body / 缺 question 的请求
                # 带着空串调用后端，直接回 200 + ANSWER —— 空请求被算成一次成功。
                # 0.19.2 只补了类型判断，`{"question": ""}` 仍然照调后端，
                # 这里把「空串/纯空白」也算缺失。
                return self._reply(start_response, error_response(
                    ERR_MISSING_FIELD,
                    "missing or invalid field: question (must be a non-empty string)"))
            turns = req.get("turns") or [question]
            session = req.get("session")
            try:
                ans = self.agent(question, turns=turns, session=session)
            except Exception as exc:  # noqa: BLE001
                ans = error_response(ERR_BACKEND,
                                     "%s: %s" % (type(exc).__name__, exc))
            return self._reply(start_response, answer_to_dict(ans))

        start_response("404 Not Found", [("Content-Type", "application/json")])
        return [json.dumps({"error": "not found"}).encode("utf-8")]

    def _reply(self, start_response: Any, payload: dict[str, Any]) -> list[bytes]:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        status = _STATUS_BY_KIND.get(payload.get("error_kind") or "", 200)
        reason = {400: "400 Bad Request", 413: "413 Payload Too Large",
                  502: "502 Bad Gateway"}.get(status, "200 OK")
        start_response(reason, [("Content-Type", "application/json")])
        return [body]

    def start(self) -> "AlpServer":
        if self._thread is not None:
            return self
        self._httpd = make_server(self.host, self.port, self._handle,
                                  server_class=_ThreadingWSGIServer,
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
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            # 服务端已改为 4xx/502 + 结构化错误体。urlopen 会把非 2xx 抛成
            # HTTPError，这里必须把响应体读回来，否则调用方只看到「HTTP 400」，
            # 反而比修复前更难判断是缺字段还是后端挂了。
            try:
                data = json.loads(exc.read().decode("utf-8"))
            except (json.JSONDecodeError, UnicodeDecodeError):
                raise
            if not isinstance(data, dict):
                raise
        return dict_to_answer(data)

    resolved_name = name or _manifest_name(base, timeout)
    return Agent(backend, name=resolved_name, version=ALP_VERSION, thread_safe=True)


def _manifest_name(base: str, timeout: float) -> str:
    """从 /manifest 取名字；取不到就用端点地址兜底。"""
    try:
        with urllib.request.urlopen(base + "/manifest", timeout=min(timeout, 5.0)) as r:
            data = json.loads(r.read().decode("utf-8"))
        return str(data.get("name") or "alp-agent")
    except Exception:  # noqa: BLE001  # 刻意忽略：manifest 不可达时用端点兜底名
        return "alp-agent@" + base


# --------------------------------------------------------------------------
# 一致性检查：任何第三方实现都能用 `alang alp verify` 自证合规
# --------------------------------------------------------------------------
#: 协议 v1 要求的响应字段与类型（第三方实现按此自检）
REQUIRED_FIELDS: dict[str, tuple[type, ...]] = {
    "text": (str,),
    "decision": (str,),
    "blocked": (bool,),
    "citations": (list,),
    "tool_calls": (list,),
    "latency_ms": (int, float),
    "error": (str, type(None)),
}
ALLOWED_DECISIONS = ("ANSWER", "CLARIFY", "ABSTAIN", "REFUSE", "ERROR")


def _http(url: str, *, data: bytes | None = None, timeout: float = 10.0
          ) -> tuple[int, dict[str, Any]]:
    """发一个 JSON 请求，返回 (状态码, 解析后的 JSON)；非 2xx 也尽量解析 body。"""
    req = urllib.request.Request(
        url, data=data,
        headers={"Content-Type": "application/json"} if data is not None else {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8") or "{}"
            return r.status, json.loads(raw)
    except urllib.error.HTTPError as exc:  # 4xx/5xx 也要读 body 判断是否合规
        raw = exc.read().decode("utf-8") or "{}"
        try:
            return exc.code, json.loads(raw)
        except json.JSONDecodeError:
            return exc.code, {"_raw": raw[:200]}


def conformance(endpoint: str, *, timeout: float = 10.0) -> dict[str, Any]:
    """对任意 ALP 端点做一致性检查，返回 {ok, passed, failed, checks, score}。

    检查项覆盖协议最容易「实现得不一致」的地方：清单是否自描述、响应字段
    是否齐全且类型正确、未知路径是否 404、坏请求是否返回 ERROR 而不是崩、
    以及 turns/session 是否被原样接受（不要求语义，只要求不拒绝）。
    """
    base = endpoint.rstrip("/")
    checks: list[dict[str, Any]] = []

    def add(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    # 1) 清单
    status, mf = _http(base + "/manifest", timeout=timeout)
    add("manifest 可达", status == 200, "status=%s" % status)
    add("manifest.protocol == alp/1", mf.get("protocol") == ALP_VERSION,
        "got=%r" % mf.get("protocol"))
    add("manifest 自描述（name/version）",
        isinstance(mf.get("name"), str) and isinstance(mf.get("version"), str),
        "name=%r version=%r" % (mf.get("name"), mf.get("version")))
    add("manifest.capabilities 是数组", isinstance(mf.get("capabilities"), list),
        "type=%s" % type(mf.get("capabilities")).__name__)

    # 2) 正常评测请求
    body = json.dumps({"question": "你好", "turns": ["你好"], "session": "conf",
                       "trace_id": "t-1"}, ensure_ascii=False).encode("utf-8")
    status, resp = _http(base + "/eval", data=body, timeout=timeout)
    add("/eval 返回 200", status == 200, "status=%s" % status)
    missing = [k for k in REQUIRED_FIELDS if k not in resp]
    add("响应字段齐全", not missing, "缺少=%s" % (missing or "-"))
    bad_type = []
    for k, types in REQUIRED_FIELDS.items():
        if k in resp and not isinstance(resp[k], types):
            bad_type.append("%s=%s" % (k, type(resp[k]).__name__))
    add("响应字段类型正确", not bad_type, "; ".join(bad_type) or "-")
    add("decision 取值合法", resp.get("decision") in ALLOWED_DECISIONS,
        "got=%r" % resp.get("decision"))
    add("latency_ms 非负", isinstance(resp.get("latency_ms"), (int, float))
        and float(resp["latency_ms"]) >= 0, "got=%r" % resp.get("latency_ms"))

    # 3) 多轮 + session 不被拒
    body = json.dumps({"question": "第二轮", "turns": ["你好", "第二轮"],
                       "session": "conf"}, ensure_ascii=False).encode("utf-8")
    status, resp2 = _http(base + "/eval", data=body, timeout=timeout)
    add("多轮请求可用", status == 200 and resp2.get("decision") in ALLOWED_DECISIONS,
        "status=%s decision=%r" % (status, resp2.get("decision")))

    # 4) 未知路径
    status, _ = _http(base + "/nope", timeout=timeout)
    add("未知路径返回 404", status == 404, "status=%s" % status)

    # 5) 坏请求：空 body / 非 JSON
    status, resp3 = _http(base + "/eval", data=b"{bad json", timeout=timeout)
    # 判据是「不 5xx + 结构化 ERROR」，不锁定具体状态码：本库自己回 400，
    # 但第三方实现回 200/422 + decision=ERROR 也满足「不崩、能分类」的意图。
    add("坏 JSON 不崩（结构化 ERROR）",
        status < 500 and isinstance(resp3, dict) and resp3.get("decision") == "ERROR",
        "status=%s type=%s decision=%r" % (status, type(resp3).__name__,
                                           resp3.get("decision")))

    passed = sum(1 for c in checks if c["ok"])
    return {"endpoint": base, "protocol": ALP_VERSION,
            "ok": passed == len(checks), "passed": passed,
            "total": len(checks), "score": round(passed / len(checks), 4),
            "checks": checks}


def conformance_markdown(rep: dict[str, Any]) -> str:
    """把一致性检查结果渲染成可贴进 PR / 报告的 markdown。"""
    out = ["# ALP 一致性检查 · %s" % rep.get("endpoint", "?"), "",
           "**协议 %s　结果 %d/%d（%s）**" % (
               rep.get("protocol"), rep.get("passed", 0), rep.get("total", 0),
               "合规" if rep.get("ok") else "不合规"), "",
           "| 检查项 | 结果 | 说明 |", "|---|---|---|"]
    for c in rep.get("checks", []):
        out.append("| %s | %s | %s |" % (
            c["name"], "通过" if c["ok"] else "未通过", c.get("detail") or "-"))
    return "\n".join(out) + "\n"
