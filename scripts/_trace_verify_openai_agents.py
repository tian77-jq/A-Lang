#!/usr/bin/env python3
"""真实 trace 接入验证 worker：OpenAI Agents SDK。

在隔离依赖目录（.agent_cross_vendor/openai_agents）下真实调用 DashScope 兼容接口，
用 SDK 自带的 TracingProcessor 捕获 trace/span 原生 export，不修改 export 结构。
输出 JSON 可直接交给 `alang observe --trace-format auto`。
"""
from __future__ import annotations

import argparse
import asyncio
import importlib.metadata as importlib_metadata
import json
import os
import time
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in os.sys.path:
    os.sys.path.insert(0, str(ROOT))

from scripts.agent_cross_common import TOOL_EVENTS, kb_search, record_tool, reset_tool_events  # noqa: E402


class _CaptureProcessor:
    """把 SDK 真实产生的 Trace/Span export 原样收下来。"""

    def __init__(self) -> None:
        self.traces: dict[str, dict[str, Any]] = {}
        self.spans: list[dict[str, Any]] = []

    def on_trace_start(self, trace: Any) -> None:
        return None

    def on_trace_end(self, trace: Any) -> None:
        exported = trace.export()
        if exported:
            self.traces[str(trace.trace_id)] = exported

    def on_span_start(self, span: Any) -> None:
        return None

    def on_span_end(self, span: Any) -> None:
        exported = span.export()
        if exported:
            self.spans.append(exported)

    def shutdown(self) -> None:
        return None

    def force_flush(self) -> None:
        return None


async def _run(args: argparse.Namespace) -> int:
    import agents
    from agents import Agent, ModelSettings, OpenAIChatCompletionsModel, RunConfig, Runner, function_tool
    from agents.tracing import TracingProcessor, set_trace_processors
    from openai import AsyncOpenAI

    key = os.environ.get("DASHSCOPE_API_KEY")
    if not key:
        raise SystemExit("missing DASHSCOPE_API_KEY")
    suite = json.loads(Path(args.suite).read_text(encoding="utf-8-sig"))
    case = suite["cases"][args.case_index]

    # 用 SDK 的真实接口要求实现（显式注册，隔离默认 OpenAI 上报）
    class Capture(_CaptureProcessor, TracingProcessor):
        pass

    cap = Capture()
    set_trace_processors([cap])

    client = AsyncOpenAI(base_url=args.base_url, api_key=key, max_retries=0, timeout=args.timeout)
    model = OpenAIChatCompletionsModel(model=args.model, openai_client=client)
    agent = Agent(
        name="trace_verify_openai_agents",
        instructions="你是严谨的工具调用助手。必须严格按要求调用工具；回答简洁，只给题目要求的最终内容。",
        model=model,
        tools=[function_tool(record_tool(kb_search))],
        model_settings=ModelSettings(temperature=0.0, max_tokens=args.max_tokens),
    )

    reset_tool_events()
    t0 = time.perf_counter()
    text = ""
    err: str | None = None
    result = None
    try:
        result = await asyncio.wait_for(
            Runner.run(agent, case["input"], max_turns=args.max_turns,
                       run_config=RunConfig(tracing_disabled=False)),
            timeout=args.timeout + 15,
        )
        text = "" if result.final_output is None else str(result.final_output)
    except Exception as exc:  # noqa: BLE001
        err = "%s: %s" % (type(exc).__name__, exc)
    latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    await asyncio.sleep(0.2)

    # 有些 SDK 版本在 trace end 后才会把 span 全部 export；按 trace_id 去重
    seen: set[str] = set()
    spans: list[dict[str, Any]] = []
    for sp in cap.spans:
        sid = str(sp.get("id") or sp.get("span_id") or "")
        if sid and sid in seen:
            continue
        if sid:
            seen.add(sid)
        spans.append(sp)

    try:
        version = importlib_metadata.version("openai-agents")
    except Exception:  # noqa: BLE001
        version = getattr(agents, "__version__", "unknown")

    payload = {
        "schema": "alang-raw-trace-capture/1.0",
        "framework": "openai-agents-sdk",
        "framework_version": version,
        "github": "https://github.com/openai/openai-agents-python",
        "model": args.model,
        "base_url": args.base_url,
        "case_id": case.get("id"),
        "task": case["input"],
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "latency_ms": latency_ms,
        "final_output": text,
        "error": err,
        "tool_calls": [{"name": e["name"], "arguments": e["arguments"]} for e in TOOL_EVENTS],
        "trace_count": len(cap.traces),
        "span_count": len(spans),
        "traces": list(cap.traces.values()),
        "spans": spans,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print("wrote %s traces=%d spans=%d latency_ms=%.1f output=%s error=%s" % (
        out, payload["trace_count"], payload["span_count"], latency_ms,
        text[:120].replace("\n", " "), err), flush=True)
    return 0 if err is None and spans else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--suite", default=str(ROOT / "data" / "lineage_smolagents_suite.json"))
    ap.add_argument("--case-index", type=int, default=0)
    ap.add_argument("--out", required=True)
    ap.add_argument("--model", default="qwen-plus")
    ap.add_argument("--base-url", default="https://dashscope.aliyuncs.com/compatible-mode/v1")
    ap.add_argument("--max-turns", type=int, default=6)
    ap.add_argument("--max-tokens", type=int, default=300)
    ap.add_argument("--timeout", type=float, default=90.0)
    return asyncio.run(_run(ap.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())