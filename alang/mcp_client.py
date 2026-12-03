"""MCP 后端 —— load("mcp://...") 把 MCP 服务器接入 A语言。

与 MCP（Model Context Protocol）生态统一：MCP 服务器暴露的工具 = 智能体的能力，
其中选一个「主工具」作为 ask。纯标准库实现，无第三方依赖。

传输与 spec 形式：
    mcp://host[:port][/path]                         → Streamable HTTP（JSON-RPC over POST）
    mcp+stdio://<executable>                         → stdio 子进程（newline-delimited JSON-RPC）
    load({"transport": "stdio", "command": "python",
          "args": ["server.py"]}, tool="ask")         → 配置字典指定 stdio 子进程

协议握手（JSON-RPC 2.0）：
    initialize → notifications/initialized → tools/list → tools/call
"""
from __future__ import annotations

import json
import os
import subprocess
import threading
import time
import urllib.error
import urllib.request
from typing import Any

from .agent import Agent, Answer

PROTOCOL_VERSION = "2024-11-05"


class McpError(Exception):
    pass


class _JsonRpc:
    def __init__(self) -> None:
        self._next_id = 1
        self._lock = threading.Lock()

    def _new_id(self) -> int:
        with self._lock:
            i = self._next_id
            self._next_id += 1
            return i

    def request(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": self._new_id(), "method": method, "params": params or {}}

    def notification(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "method": method, "params": params or {}}


# --------------------------------------------------------------------------
# SSE 解析（Streamable HTTP 的流式响应）
# --------------------------------------------------------------------------
def _parse_sse(raw: str) -> list[Any]:
    """解析 text/event-stream 完整文本，返回每个事件 data 字段 JSON 解析后的对象列表。

    支持：多事件、多行 data（换行拼接）、CRLF 行尾、event/id 字段、注释行。
    （保留此函数：自测与无流式场景仍可用，也作为增量解码器的语义参照。）"""
    events: list[Any] = []
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    for block in text.split("\n\n"):
        data_lines: list[str] = []
        for line in block.split("\n"):
            if line.startswith("data:"):
                data_lines.append(line[5:].lstrip())
        if data_lines:
            data = "\n".join(data_lines).strip()
            if data:
                try:
                    events.append(json.loads(data))
                except json.JSONDecodeError:
                    continue
    return events


class _SseDecoder:
    """增量 SSE 解码器：边收边解析，逐块喂入字节，产出完整事件对象。

    维护一个行缓冲区，检测到空行（事件边界）即结算一个事件；
    `[DONE]`、注释行、event:/id:/retry: 字段被跳过。"""

    def __init__(self) -> None:
        self._buf = ""            # 未结算的残行文本
        self._data: list[str] = []  # 当前事件累积的 data 行

    def feed(self, chunk: bytes) -> list[Any]:
        """喂入一段字节，返回这段里结算出的完整事件对象列表。"""
        out: list[Any] = []
        text = self._buf + chunk.decode("utf-8")
        self._buf = ""
        # 统一行尾，但保留“跨块未收尾的行”在 _buf 里
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        # 若最后一段不是以 \n 结尾，说明残行未收尾，留到下块
        if not text.endswith("\n"):
            idx = text.rfind("\n")
            if idx == -1:
                self._buf = text
                return out
            self._buf = text[idx + 1:]
            text = text[:idx + 1]

        for line in text.split("\n"):
            if line == "":
                # 事件边界：结算
                if self._data:
                    data = "\n".join(self._data).strip()
                    self._data = []
                    if data and data != "[DONE]":
                        try:
                            obj = json.loads(data)
                        except json.JSONDecodeError:
                            continue
                        if isinstance(obj, dict):
                            out.append(obj)
            elif line.startswith("data:"):
                self._data.append(line[5:].lstrip())
            # 其余（event:/id:/retry:/注释/空字段）忽略
        return out

    def flush(self) -> list[Any]:
        """流结束后结算残留在缓冲里的最后事件。"""
        tail = self._buf
        self._buf = ""
        if tail:
            for line in tail.split("\n"):
                if line.startswith("data:"):
                    self._data.append(line[5:].lstrip())
        out: list[Any] = []
        if self._data:
            data = "\n".join(self._data).strip()
            self._data = []
            if data and data != "[DONE]":
                try:
                    obj = json.loads(data)
                except json.JSONDecodeError:
                    obj = None
                if isinstance(obj, dict):
                    out.append(obj)
        return out


# --------------------------------------------------------------------------
# HTTP 传输（Streamable HTTP）
# --------------------------------------------------------------------------
class HttpMcpClient:
    def __init__(self, url: str, timeout: float = 15.0) -> None:
        self.url = url.rstrip("/")
        self.timeout = timeout
        self.rpc = _JsonRpc()
        self.server_info: dict[str, Any] = {}
        self.tools: list[dict[str, Any]] = []

    def _post(self, payload: dict[str, Any]) -> dict[str, Any]:
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(self.url, data=body, headers={
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        })
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                ct = r.headers.get("Content-Type", "")
                if "text/event-stream" in ct:
                    return self._read_sse_stream(r)
                raw = r.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            raise McpError("HTTP %s" % e.code) from e
        # 通知（notifications/initialized 等）按 MCP 规范回 202 Accepted + **空正文**。
        # 之前这里无条件 json.loads(raw)，遇到合规服务器就炸 "Expecting value"，
        # 表现为「MCP HTTP 连不上」，其实是客户端不认空响应。
        if not raw.strip():
            return {}
        try:
            return json.loads(raw)
        except json.JSONDecodeError as exc:
            raise McpError("响应不是合法 JSON: %r" % raw[:120]) from exc

    def _read_sse_stream(self, r: Any) -> dict[str, Any]:
        """真正的流式边收边解析：逐块读取，每结算一个事件立即返回，不整读。"""
        dec = _SseDecoder()
        while True:
            chunk = r.read(1024)
            if not chunk:
                break
            for ev in dec.feed(chunk):
                if isinstance(ev, dict):
                    return ev
        for ev in dec.flush():
            if isinstance(ev, dict):
                return ev
        raise McpError("SSE 响应无有效 JSON 事件")

    def _parse(self, raw: str, content_type: str = "") -> dict[str, Any]:
        if "text/event-stream" in content_type or raw.lstrip().startswith("data:"):
            events = _parse_sse(raw)
            for ev in reversed(events):
                if isinstance(ev, dict):
                    return ev
            raise McpError("SSE 响应无有效 JSON 事件")
        return json.loads(raw)

    def connect(self) -> None:
        resp = self._post(self.rpc.request("initialize", {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "alang", "version": "0.2.0"},
        }))
        if "error" in resp:
            raise McpError("initialize: %s" % resp["error"])
        self.server_info = resp.get("result", {})
        self._post(self.rpc.notification("notifications/initialized"))
        self.tools = self.list_tools()

    def list_tools(self) -> list[dict[str, Any]]:
        resp = self._post(self.rpc.request("tools/list"))
        if "error" in resp:
            raise McpError("tools/list: %s" % resp["error"])
        return (resp.get("result") or {}).get("tools", [])

    def call_tool(self, name: str, arguments: dict[str, Any]) -> list[dict[str, Any]]:
        resp = self._post(self.rpc.request("tools/call", {"name": name, "arguments": arguments}))
        if "error" in resp:
            raise McpError("tools/call: %s" % resp["error"])
        result = resp.get("result") or {}
        if result.get("isError"):
            raise McpError("tool 返回错误: %s" % result.get("content"))
        return result.get("content", [])

    def close(self) -> None:
        pass


# --------------------------------------------------------------------------
# stdio 传输（子进程）
# --------------------------------------------------------------------------
class StdioMcpClient:
    def __init__(self, command: str, args: list[str] | None = None,
                 env: dict[str, str] | None = None, timeout: float = 15.0) -> None:
        self.command = command
        self.args = list(args or [])
        self.env = env
        self.timeout = timeout
        self.rpc = _JsonRpc()
        self.proc: subprocess.Popen | None = None
        self.server_info: dict[str, Any] = {}
        self.tools: list[dict[str, Any]] = []
        self._pending: dict[int, list[dict[str, Any]]] = {}
        self._lock = threading.Lock()

    def _read_loop(self) -> None:
        assert self.proc is not None
        for line in self.proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            mid = msg.get("id")
            if mid is not None:
                with self._lock:
                    buf = self._pending.pop(mid, None)
                if buf is not None:
                    buf.append(msg)

    def connect(self) -> None:
        full_env = dict(os.environ)
        if self.env:
            full_env.update(self.env)
        self.proc = subprocess.Popen(
            [self.command] + self.args,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, bufsize=1, env=full_env,
        )
        threading.Thread(target=self._read_loop, daemon=True).start()
        resp = self._request("initialize", {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "alang", "version": "0.2.0"},
        })
        if "error" in resp:
            raise McpError("initialize: %s" % resp["error"])
        self.server_info = resp.get("result", {})
        self._notify("notifications/initialized")
        self.tools = self.list_tools()

    def _request(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        assert self.proc is not None
        msg = self.rpc.request(method, params)
        buf: list[dict[str, Any]] = []
        with self._lock:
            self._pending[msg["id"]] = buf
        self.proc.stdin.write(json.dumps(msg) + "\n")
        self.proc.stdin.flush()
        deadline = time.time() + self.timeout
        while time.time() < deadline:
            with self._lock:
                if buf:
                    return buf[0]
            time.sleep(0.01)
        raise McpError("stdio 请求超时: %s" % method)

    def _notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        assert self.proc is not None
        msg = self.rpc.notification(method, params)
        self.proc.stdin.write(json.dumps(msg) + "\n")
        self.proc.stdin.flush()

    def list_tools(self) -> list[dict[str, Any]]:
        resp = self._request("tools/list")
        if "error" in resp:
            raise McpError("tools/list: %s" % resp["error"])
        return (resp.get("result") or {}).get("tools", [])

    def call_tool(self, name: str, arguments: dict[str, Any]) -> list[dict[str, Any]]:
        resp = self._request("tools/call", {"name": name, "arguments": arguments})
        if "error" in resp:
            raise McpError("tools/call: %s" % resp["error"])
        result = resp.get("result") or {}
        if result.get("isError"):
            raise McpError("tool 返回错误: %s" % result.get("content"))
        return result.get("content", [])

    def close(self) -> None:
        if self.proc is not None:
            try:
                self.proc.terminate()
            except Exception:  # noqa: BLE001  # 刻意忽略：子进程可能已退出
                pass


# --------------------------------------------------------------------------
# spec 解析与 Agent 装配
# --------------------------------------------------------------------------
def _parse_spec(spec: str) -> dict[str, Any]:
    if spec.startswith("mcp://"):
        return {"transport": "http", "url": "http://" + spec[len("mcp://"):]}
    if spec.startswith("mcp+stdio://"):
        return {"transport": "stdio", "command": spec[len("mcp+stdio://"):]}
    raise McpError("无法解析 MCP spec: %r（支持 mcp://host[:port] 或 mcp+stdio://<executable>）" % spec)


def _pick_tool(tools: list[dict[str, Any]], tool: str | None) -> str:
    names = [t.get("name") for t in tools if t.get("name")]
    if not names:
        raise McpError("MCP 服务器未暴露任何工具")
    if tool:
        if tool not in names:
            raise McpError("工具 %r 不存在，可用：%s" % (tool, ", ".join(names)))
        return tool
    if len(names) == 1:
        return names[0]
    for preferred in ("ask", "chat", "answer", "query", "run", "predict", "agent", "echo"):
        if preferred in names:
            return preferred
    return names[0]


#: 常见「把用户问题塞进去」的参数名，按优先级排列。
#: MCP 没有规定工具参数必须叫 question，写死会导致 query/expression/prompt 类工具全部报参数缺失。
_ARG_CANDIDATES = ("question", "query", "prompt", "text", "input", "message",
                   "q", "content", "sentence", "keyword", "keywords")


def _tool_schema(tools: list[dict[str, Any]], name: str) -> dict[str, Any]:
    for t in tools:
        if t.get("name") == name:
            return t.get("inputSchema") or t.get("input_schema") or {}
    return {}


def _pick_arg(tools: list[dict[str, Any]], tool_name: str,
              override: str | None = None) -> str:
    """按工具 inputSchema 推断承载问题文本的参数名。

    顺序：显式 override → 常见命名 → 唯一 required → 唯一 property → 第一个 property。
    全都推断不出来才退回 "question"（并保留旧行为）。
    """
    if override:
        return override
    schema = _tool_schema(tools, tool_name)
    props = schema.get("properties") or {}
    if not props:
        return "question"
    for cand in _ARG_CANDIDATES:
        if cand in props:
            return cand
    required = [r for r in (schema.get("required") or []) if r in props]
    if len(required) == 1:
        return required[0]
    if len(props) == 1:
        return next(iter(props))
    return next(iter(props))


def _content_text(content: list[dict[str, Any]]) -> str:
    parts = []
    for c in content or []:
        if c.get("type") == "text" and c.get("text"):
            parts.append(str(c["text"]))
        elif c.get("type") == "image":
            parts.append("[image]")
        else:
            parts.append(json.dumps(c, ensure_ascii=False))
    return "\n".join(parts) if parts else ""


def _server_name(client: Any, conf: dict[str, Any]) -> str:
    if conf.get("name"):
        return str(conf["name"])
    info = client.server_info or {}
    if info.get("name"):
        return str(info["name"])
    if isinstance(client, StdioMcpClient):
        return os.path.basename(client.command)
    return "mcp"


def mcp_agent(spec: Any, **cfg: Any) -> Agent:
    """把 MCP 服务器装配成 A语言 Agent。cfg 可含 tool / name / version / timeout。"""
    conf = dict(spec) if isinstance(spec, dict) else _parse_spec(spec)
    transport = conf.get("transport", "http")
    tool = cfg.get("tool") or conf.get("tool")
    timeout = float(conf.get("timeout") or cfg.get("timeout") or 15.0)

    if transport == "http":
        url = conf.get("url")
        if not url:
            raise McpError("HTTP 传输需要 url")
        client: Any = HttpMcpClient(url, timeout=timeout)
    elif transport == "stdio":
        command = conf.get("command")
        if not command:
            raise McpError("stdio 传输需要 command")
        client = StdioMcpClient(command, args=conf.get("args"),
                                env=conf.get("env"), timeout=timeout)
    else:
        raise McpError("未知传输 %r（支持 http / stdio）" % transport)

    client.connect()
    tools = client.tools
    tool_name = _pick_tool(tools, tool)
    arg_name = _pick_arg(tools, tool_name,
                         override=str(conf.get("arg") or cfg.get("arg") or "") or None)
    name = _server_name(client, conf)
    version = str(conf.get("version") or cfg.get("version") or "0.0.0")

    def backend(question: str, turns: list[str] | None = None,
                session: str | None = None, **kw: Any) -> Answer:
        # 参数名按 schema 推断，不再写死 question：query/expression/prompt 类工具也能直接用
        content = client.call_tool(tool_name, {arg_name: question})
        return Answer(text=_content_text(content), decision="ANSWER",
                      raw={"mcp_tool": tool_name, "mcp_arg": arg_name,
                           "mcp_content": content})

    def describe() -> dict[str, Any]:
        return {"transport": transport, "server_info": client.server_info,
                "tools": [t.get("name") for t in tools],
                "tool": tool_name, "arg": arg_name}

    def health() -> dict[str, Any]:
        return {"ok": True, "transport": transport, "n_tools": len(tools)}

    def close() -> None:
        client.close()

    return Agent(backend, name=name, version=version,
                 describe=describe, health=health, close=close,
                 thread_safe=(transport == "http"))
