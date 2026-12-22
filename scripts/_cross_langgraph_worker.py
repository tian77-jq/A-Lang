#!/usr/bin/env python3
"""跨框架横向实测 worker：LangGraph（langchain-ai/langgraph）StateGraph 手工 ReAct 图。

用 StateGraph + ToolNode + tools_condition 显式搭图，避免依赖已弃用的
create_react_agent 辅助函数；同一模型、同一工具、同一 max_steps 口径。
"""
from __future__ import annotations

import argparse
import json
import os
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from scripts.agent_cross_common import ALL_TOOLS, TOOL_EVENTS, cost_cny, parse_json_object, record_tool, reset_tool_events

SYSTEM = "你是严谨的工具调用助手。必须严格按要求调用工具；回答简洁，只给题目要求的最终内容。"


def text_of(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict):
                parts.append(str(item.get("text", "")))
            else:
                parts.append(str(item))
        return "".join(parts)
    return "" if content is None else str(content)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--suite", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--max-steps", type=int, default=8)
    ap.add_argument("--model", default="qwen-plus")
    ap.add_argument("--base-url", default="https://dashscope.aliyuncs.com/compatible-mode/v1")
    ap.add_argument("--max-tokens", type=int, default=1000)
    ap.add_argument("--timeout", type=float, default=90.0)
    args = ap.parse_args()

    import langgraph
    from importlib import metadata as importlib_metadata
    from langchain_core.callbacks import BaseCallbackHandler
    from langchain_core.messages import SystemMessage
    from langchain_core.tools import tool
    from langchain_openai import ChatOpenAI
    from langgraph.graph import END, START, MessagesState, StateGraph
    from langgraph.prebuilt import ToolNode, tools_condition

    key = os.environ.get("DASHSCOPE_API_KEY")
    if not key:
        raise SystemExit("missing DASHSCOPE_API_KEY")
    suite = json.loads(Path(args.suite).read_text(encoding="utf-8-sig"))

    class UsageHandler(BaseCallbackHandler):
        def __init__(self) -> None:
            self.input_tokens = 0
            self.output_tokens = 0
            self.calls = 0

        def on_llm_end(self, response: Any, **kwargs: Any) -> None:
            self.calls += 1
            for generation_list in getattr(response, "generations", []) or []:
                for generation in generation_list:
                    msg = getattr(generation, "message", None)
                    if msg is None:
                        continue
                    usage = getattr(msg, "usage_metadata", None) or {}
                    if usage:
                        self.input_tokens += int(usage.get("input_tokens", 0) or 0)
                        self.output_tokens += int(usage.get("output_tokens", 0) or 0)
                    else:
                        tu = (getattr(msg, "response_metadata", None) or {}).get("token_usage", {}) or {}
                        self.input_tokens += int(tu.get("prompt_tokens", 0) or 0)
                        self.output_tokens += int(tu.get("completion_tokens", 0) or 0)

    llm = ChatOpenAI(
        model=args.model, base_url=args.base_url, api_key=key,
        temperature=0.0, max_retries=0, timeout=args.timeout,
        max_completion_tokens=args.max_tokens,
    )
    tools = [tool(record_tool(fn)) for fn in ALL_TOOLS]
    llm_with_tools = llm.bind_tools(tools)

    def call_model(state: MessagesState) -> dict[str, Any]:
        response = llm_with_tools.invoke([SystemMessage(content=SYSTEM)] + state["messages"])
        return {"messages": [response]}

    builder = StateGraph(MessagesState)
    builder.add_node("agent", call_model)
    builder.add_node("tools", ToolNode(tools))
    builder.add_edge(START, "agent")
    builder.add_conditional_edges("agent", tools_condition, {"tools": "tools", END: END})
    builder.add_edge("tools", "agent")
    graph = builder.compile()

    attempts: list[dict[str, Any]] = []
    for case in suite["cases"]:
        for rep in range(1, args.repeat + 1):
            reset_tool_events()
            handler = UsageHandler()
            t0 = time.perf_counter()
            err = None
            text = ""
            try:
                res = graph.invoke(
                    {"messages": [{"role": "user", "content": case["input"]}]},
                    config={"callbacks": [handler], "recursion_limit": args.max_steps * 2 + 1},
                )
                text = text_of(res["messages"][-1].content)
            except Exception as exc:  # noqa: BLE001
                err = "%s: %s" % (type(exc).__name__, exc)
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
            tool_calls = [{"name": e["name"], "arguments": e["arguments"]} for e in TOOL_EVENTS]
            cost = cost_cny(handler.input_tokens, handler.output_tokens)
            attempts.append({
                "case_id": case["id"], "repeat": rep, "text": text, "error": err,
                "latency_ms": latency_ms, "tool_calls": tool_calls,
                "api_calls": handler.calls,
                "input_tokens": handler.input_tokens, "output_tokens": handler.output_tokens,
                "cost_cny": cost, "raw": parse_json_object(text),
            })
            print("[%s #%d] %s calls=%s tools=%s cost=%.6f lat=%.0fms text=%s" % (
                case["id"], rep, "OK" if not err else "ERR", handler.calls,
                [t["name"] for t in tool_calls], cost, latency_ms,
                (text or err or "")[:100].replace("\n", " ")), flush=True)

    try:
        langgraph_version = importlib_metadata.version("langgraph")
    except Exception:  # noqa: BLE001
        langgraph_version = getattr(langgraph, "__version__", "unknown")
    meta = {
        "schema": "alang-cross-framework-attempts/1.0",
        "framework": "langgraph",
        "framework_version": langgraph_version,
        "github": "https://github.com/langchain-ai/langgraph",
        "model": args.model, "base_url": args.base_url, "repeat": args.repeat,
        "max_steps": args.max_steps, "max_tokens": args.max_tokens,
        "suite": str(args.suite),
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "price_note": "qwen-plus 输入 0.8 元/百万 token，输出 2.0 元/百万 token；不含缓存/阶梯折扣",
        "attempts": attempts,
    }
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print("WROTE", args.out, len(attempts), "attempts", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())