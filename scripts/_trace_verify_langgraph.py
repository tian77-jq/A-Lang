#!/usr/bin/env python3
"""真实 trace 接入验证 worker：LangGraph StateGraph + LangChain callbacks。

真实调用 DashScope 兼容接口，通过 LangChain BaseCallbackHandler 记录每个
chain/llm/tool run（LangSmith run 风格字段），输出可直接交给
`alang observe --trace-format langgraph|auto`。
"""
from __future__ import annotations

import argparse
import importlib.metadata as importlib_metadata
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in os.sys.path:
    os.sys.path.insert(0, str(ROOT))

from scripts.agent_cross_common import TOOL_EVENTS, kb_search, record_tool, reset_tool_events  # noqa: E402


def _iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class TraceCapture:
    """LangChain callback handler，产出 LangSmith run 风格记录（不依赖 LangSmith）。"""

    def __init__(self) -> None:
        from langchain_core.callbacks import BaseCallbackHandler

        self._base = BaseCallbackHandler
        self.runs: list[dict[str, Any]] = []
        self.by: dict[str, dict[str, Any]] = {}

    def _mk(self, run_id: Any, parent: Any, name: str, rtype: str,
            model: str | None = None, metadata: dict[str, Any] | None = None) -> dict[str, Any]:
        rid = str(run_id)
        pid = str(parent) if parent else None
        if rid in self.by:
            return self.by[rid]
        trace_id = self.by[pid]["trace_id"] if pid in self.by else rid
        rec: dict[str, Any] = {
            "id": rid,
            "trace_id": trace_id,
            "parent_run_id": pid,
            "name": name or rtype,
            "run_type": rtype,
            "start_time": _iso(),
            "end_time": None,
            "error": None,
        }
        if model:
            rec["model"] = model
        if metadata:
            rec["extra"] = {"metadata": metadata}
        self.runs.append(rec)
        self.by[rid] = rec
        return rec

    def _end(self, run_id: Any, error: Any = None) -> None:
        rec = self.by.get(str(run_id))
        if not rec:
            return
        if rec.get("end_time") is None:
            rec["end_time"] = _iso()
        if error is not None:
            rec["error"] = str(error)

    # chain / graph nodes
    def on_chain_start(self, serialized: Any, inputs: Any, run_id: Any = None,
                       parent_run_id: Any = None, name: str | None = None,
                       metadata: dict[str, Any] | None = None, **kwargs: Any) -> None:
        self._mk(run_id, parent_run_id,
                 name or (serialized or {}).get("name") or "chain", "chain", metadata=metadata)

    def on_chain_end(self, outputs: Any, run_id: Any = None, **kwargs: Any) -> None:
        self._end(run_id)

    def on_chain_error(self, error: Any, run_id: Any = None, **kwargs: Any) -> None:
        self._end(run_id, error)

    # chat / llm
    def on_chat_model_start(self, serialized: Any, messages: Any, run_id: Any = None,
                            parent_run_id: Any = None, metadata: dict[str, Any] | None = None,
                            **kwargs: Any) -> None:
        md = dict(metadata or {})
        md.update(kwargs.get("invocation_params") or {})
        model = md.get("ls_model_name") or md.get("model_name") or md.get("model")
        self._mk(run_id, parent_run_id,
                 md.get("ls_model_name") or md.get("model_name") or "chat_model",
                 "llm", model=model, metadata=md)

    def on_llm_start(self, serialized: Any, prompts: Any, run_id: Any = None,
                     parent_run_id: Any = None, metadata: dict[str, Any] | None = None,
                     **kwargs: Any) -> None:
        md = dict(metadata or {})
        md.update(kwargs.get("invocation_params") or {})
        model = md.get("ls_model_name") or md.get("model_name") or md.get("model")
        self._mk(run_id, parent_run_id,
                 md.get("ls_model_name") or md.get("model_name") or "llm",
                 "llm", model=model, metadata=md)

    def on_llm_end(self, response: Any, run_id: Any = None, **kwargs: Any) -> None:
        rec = self.by.get(str(run_id))
        in_t = out_t = tot = 0
        llm_output = getattr(response, "llm_output", None) or {}
        usage = llm_output.get("token_usage") or llm_output.get("usage") or {}
        if isinstance(usage, dict):
            in_t = int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
            out_t = int(usage.get("completion_tokens") or usage.get("output_tokens") or 0)
            tot = int(usage.get("total_tokens") or 0)
        for generation_list in getattr(response, "generations", []) or []:
            for generation in generation_list:
                msg = getattr(generation, "message", None)
                um = getattr(msg, "usage_metadata", None) if msg is not None else None
                if isinstance(um, dict) and um:
                    in_t = int(um.get("input_tokens") or 0)
                    out_t = int(um.get("output_tokens") or 0)
                    tot = int(um.get("total_tokens") or in_t + out_t)
                if rec is not None and msg is not None:
                    rm = getattr(msg, "response_metadata", None) or {}
                    prev = rec.get("response_model")
                    rec["response_model"] = rm.get("model_name") or rm.get("model") or prev
        if rec is not None:
            rec["prompt_tokens"] = in_t
            rec["completion_tokens"] = out_t
            rec["total_tokens"] = tot or (in_t + out_t)
        self._end(run_id)

    def on_llm_error(self, error: Any, run_id: Any = None, **kwargs: Any) -> None:
        self._end(run_id, error)

    # tools
    def on_tool_start(self, serialized: Any, input_str: str, run_id: Any = None,
                      parent_run_id: Any = None, name: str | None = None,
                      **kwargs: Any) -> None:
        self._mk(run_id, parent_run_id,
                 name or (serialized or {}).get("name") or "tool", "tool")

    def on_tool_end(self, output: Any, run_id: Any = None, **kwargs: Any) -> None:
        self._end(run_id)

    def on_tool_error(self, error: Any, run_id: Any = None, **kwargs: Any) -> None:
        self._end(run_id, error)


def _make_handler() -> Any:
    # 继承 BaseCallbackHandler 以便 LangChain 回调管理器接受
    from langchain_core.callbacks import BaseCallbackHandler

    class Handler(TraceCapture, BaseCallbackHandler):
        pass

    return Handler()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--suite", default=str(ROOT / "data" / "lineage_smolagents_suite.json"))
    ap.add_argument("--case-index", type=int, default=0)
    ap.add_argument("--out", required=True)
    ap.add_argument("--model", default="qwen-plus")
    ap.add_argument("--base-url", default="https://dashscope.aliyuncs.com/compatible-mode/v1")
    ap.add_argument("--max-steps", type=int, default=6)
    ap.add_argument("--max-tokens", type=int, default=300)
    ap.add_argument("--timeout", type=float, default=90.0)
    args = ap.parse_args()

    key = os.environ.get("DASHSCOPE_API_KEY")
    if not key:
        raise SystemExit("missing DASHSCOPE_API_KEY")

    from langchain_core.messages import SystemMessage
    from langchain_core.tools import tool
    from langchain_openai import ChatOpenAI
    from langgraph.graph import END, START, MessagesState, StateGraph
    from langgraph.prebuilt import ToolNode, tools_condition

    suite = json.loads(Path(args.suite).read_text(encoding="utf-8-sig"))
    case = suite["cases"][args.case_index]

    llm = ChatOpenAI(
        model=args.model, base_url=args.base_url, api_key=key,
        temperature=0.0, max_retries=0, timeout=args.timeout,
        max_completion_tokens=args.max_tokens,
    )
    tools = [tool(record_tool(kb_search))]
    llm_with_tools = llm.bind_tools(tools)

    def call_model(state: MessagesState) -> dict[str, Any]:
        response = llm_with_tools.invoke(
            [SystemMessage(content="你是严谨的工具调用助手。必须严格按要求调用工具；回答简洁，只给题目要求的最终内容。")]
            + state["messages"]
        )
        return {"messages": [response]}

    builder = StateGraph(MessagesState)
    builder.add_node("agent", call_model)
    builder.add_node("tools", ToolNode(tools))
    builder.add_edge(START, "agent")
    builder.add_conditional_edges("agent", tools_condition, {"tools": "tools", END: END})
    builder.add_edge("tools", "agent")
    graph = builder.compile()

    reset_tool_events()
    handler = _make_handler()
    t0 = time.perf_counter()
    text = ""
    err: str | None = None
    try:
        res = graph.invoke(
            {"messages": [{"role": "user", "content": case["input"]}]},
            config={"callbacks": [handler], "recursion_limit": args.max_steps * 2 + 1},
        )
        last = res["messages"][-1].content
        if isinstance(last, str):
            text = last
        elif isinstance(last, list):
            text = "".join(str(x.get("text", "")) if isinstance(x, dict) else str(x) for x in last)
        else:
            text = "" if last is None else str(last)
    except Exception as exc:  # noqa: BLE001
        err = "%s: %s" % (type(exc).__name__, exc)
    latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)

    try:
        version = importlib_metadata.version("langgraph")
    except Exception:  # noqa: BLE001
        version = "unknown"

    payload = {
        "schema": "alang-raw-trace-capture/1.0",
        "framework": "langgraph",
        "framework_version": version,
        "github": "https://github.com/langchain-ai/langgraph",
        "model": args.model,
        "base_url": args.base_url,
        "case_id": case.get("id"),
        "task": case["input"],
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "latency_ms": latency_ms,
        "final_output": text,
        "error": err,
        "tool_calls": [{"name": e["name"], "arguments": e["arguments"]} for e in TOOL_EVENTS],
        "run_count": len(handler.runs),
        "runs": handler.runs,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print("wrote %s runs=%d latency_ms=%.1f output=%s error=%s" % (
        out, len(handler.runs), latency_ms, text[:120].replace("\n", " "), err), flush=True)
    return 0 if err is None and handler.runs else 1


if __name__ == "__main__":
    raise SystemExit(main())