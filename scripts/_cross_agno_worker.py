#!/usr/bin/env python3
"""跨框架横向实测 worker：Agno（agno-agi/agno）单 Agent 工具路径。

Agno 默认把 system 消息映射为 OpenAI 的 developer 角色；DashScope 兼容端点不接受
developer 角色，因此这里显式传 role_map 将 system/developer 都映射为 system。
其余设置与另外两个框架保持一致：同一 qwen-plus、temperature=0、同一工具与步数上限。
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
ROLE_MAP = {"system": "system", "developer": "system", "user": "user", "assistant": "assistant", "tool": "tool"}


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

    import agno
    from agno.agent import Agent
    from agno.models.openai import OpenAIChat

    key = os.environ.get("DASHSCOPE_API_KEY")
    if not key:
        raise SystemExit("missing DASHSCOPE_API_KEY")
    suite = json.loads(Path(args.suite).read_text(encoding="utf-8-sig"))
    tools = [record_tool(fn) for fn in ALL_TOOLS]

    def make_agent() -> Any:
        model = OpenAIChat(
            id=args.model, base_url=args.base_url, api_key=key,
            temperature=0.0, max_tokens=args.max_tokens, timeout=args.timeout,
            role_map=ROLE_MAP,
        )
        return Agent(
            model=model, tools=tools, instructions=SYSTEM,
            markdown=False, telemetry=False, debug_mode=False,
            tool_call_limit=args.max_steps,
        )

    attempts: list[dict[str, Any]] = []
    for case in suite["cases"]:
        for rep in range(1, args.repeat + 1):
            reset_tool_events()
            t0 = time.perf_counter()
            err = None
            text = ""
            in_tok = out_tok = api_calls = 0
            try:
                out = make_agent().run(case["input"])
                text = "" if getattr(out, "content", None) is None else str(out.content)
                metrics = getattr(out, "metrics", None)
                in_tok = int(getattr(metrics, "input_tokens", 0) or 0)
                out_tok = int(getattr(metrics, "output_tokens", 0) or 0)
                status = str(getattr(out, "status", "") or "")
                if ("error" in status.lower() or "fail" in status.lower()) and not TOOL_EVENTS:
                    err = text[:300] or status
                api_calls = sum(
                    1 for m in (getattr(out, "messages", None) or [])
                    if str(getattr(m, "role", "")) == "assistant"
                    and getattr(m, "metrics", None) is not None
                    and int(getattr(m.metrics, "input_tokens", 0) or 0) > 0
                )
            except Exception as exc:  # noqa: BLE001
                err = "%s: %s" % (type(exc).__name__, exc)
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
            tool_calls = [{"name": e["name"], "arguments": e["arguments"]} for e in TOOL_EVENTS]
            cost = cost_cny(in_tok, out_tok)
            attempts.append({
                "case_id": case["id"], "repeat": rep, "text": text, "error": err,
                "latency_ms": latency_ms, "tool_calls": tool_calls,
                "api_calls": api_calls, "input_tokens": in_tok, "output_tokens": out_tok,
                "cost_cny": cost, "raw": parse_json_object(text),
            })
            print("[%s #%d] %s calls=%s tools=%s cost=%.6f lat=%.0fms text=%s" % (
                case["id"], rep, "OK" if not err else "ERR", api_calls,
                [t["name"] for t in tool_calls], cost, latency_ms,
                (text or err or "")[:100].replace("\n", " ")), flush=True)

    meta = {
        "schema": "alang-cross-framework-attempts/1.0",
        "framework": "agno",
        "framework_version": getattr(agno, "__version__", "unknown"),
        "github": "https://github.com/agno-agi/agno",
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