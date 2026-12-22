#!/usr/bin/env python3
"""跨框架横向实测 worker：OpenAI Agents SDK（openai/openai-agents-python）。

隔离目录由编排器通过 PYTHONPATH 注入。本 worker 只真实运行并记录原始轨迹/用量，
不在本文件内打分；统一评分在 scripts/run_agent_crossframework.py 中用 A-Lang 完成。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from scripts.agent_cross_common import ALL_TOOLS, TOOL_EVENTS, cost_cny, parse_json_object, record_tool, reset_tool_events


async def run_one(agent: Any, prompt: str, max_turns: int, timeout_s: float) -> tuple[str, Any, str | None]:
    from agents import RunConfig, Runner

    try:
        result = await asyncio.wait_for(
            Runner.run(agent, prompt, max_turns=max_turns, run_config=RunConfig(tracing_disabled=True)),
            timeout=timeout_s,
        )
        text = "" if result.final_output is None else str(result.final_output)
        return text, result, None
    except Exception as exc:  # noqa: BLE001
        return "", None, "%s: %s" % (type(exc).__name__, exc)


async def async_main(args: argparse.Namespace) -> int:
    import agents
    from agents import Agent, ModelSettings, OpenAIChatCompletionsModel, function_tool
    from openai import AsyncOpenAI

    key = os.environ.get("DASHSCOPE_API_KEY")
    if not key:
        raise SystemExit("missing DASHSCOPE_API_KEY")
    suite = json.loads(Path(args.suite).read_text(encoding="utf-8-sig"))

    client = AsyncOpenAI(base_url=args.base_url, api_key=key, max_retries=0, timeout=args.timeout)
    model = OpenAIChatCompletionsModel(model=args.model, openai_client=client)
    tools = [function_tool(record_tool(fn)) for fn in ALL_TOOLS]
    agent = Agent(
        name="cross_framework_benchmark",
        instructions="你是严谨的工具调用助手。必须严格按要求调用工具；回答简洁，只给题目要求的最终内容。",
        model=model,
        tools=tools,
        model_settings=ModelSettings(temperature=0.0, max_tokens=args.max_tokens),
    )

    attempts: list[dict[str, Any]] = []
    for case in suite["cases"]:
        for rep in range(1, args.repeat + 1):
            reset_tool_events()
            t0 = time.perf_counter()
            text, result, err = await run_one(agent, case["input"], args.max_steps, args.timeout + 10)
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
            usage = getattr(result, "context_wrapper", None)
            usage = getattr(usage, "usage", None) if usage is not None else None
            in_tok = int(getattr(usage, "input_tokens", 0) or 0)
            out_tok = int(getattr(usage, "output_tokens", 0) or 0)
            api_calls = int(getattr(usage, "requests", 0) or 0)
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
        "framework": "openai-agents-sdk",
        "framework_version": getattr(agents, "__version__", "unknown"),
        "github": "https://github.com/openai/openai-agents-python",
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
    return asyncio.run(async_main(args))


if __name__ == "__main__":
    raise SystemExit(main())