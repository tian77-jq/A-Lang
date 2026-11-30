#!/usr/bin/env python3
"""一个最小 MCP 服务器（stdio 传输），供 A语言 load 自测。

实现 JSON-RPC 2.0 over stdio：initialize / tools/list / tools/call / ping。
暴露一个工具 `echo`：回显输入 question。

用法（供 alang 装配）：
    from alang import load
    agent = load({"transport": "stdio", "command": sys.executable,
                  "args": ["examples/mcp_echo_server.py"]}, tool="echo")
    print(agent("你好"))
"""
import json
import sys

TOOLS = [
    {
        "name": "echo",
        "description": "回显输入问题（演示用 MCP 智能体）",
        "inputSchema": {
            "type": "object",
            "properties": {"question": {"type": "string"}},
        },
    },
]


def handle(req):
    method = req.get("method")
    rid = req.get("id")
    if method == "initialize":
        return {"jsonrpc": "2.0", "id": rid, "result": {
            "protocolVersion": "2024-11-05",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "echo-server", "version": "0.1.0"},
        }}
    if method == "notifications/initialized":
        return None
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": rid, "result": {"tools": TOOLS}}
    if method == "tools/call":
        args = (req.get("params") or {}).get("arguments", {})
        q = args.get("question", "")
        return {"jsonrpc": "2.0", "id": rid, "result": {
            "content": [{"type": "text", "text": "MCP回显：" + q}],
            "isError": False,
        }}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": rid, "result": {}}
    return {"jsonrpc": "2.0", "id": rid,
            "error": {"code": -32601, "message": "unknown method"}}


if __name__ == "__main__":
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            continue
        resp = handle(req)
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
