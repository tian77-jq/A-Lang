"""pydantic-ai 版本谱系实验 worker。

只做一件事：在一个指定版本的独立环境里，用同一套题、同一模型跑 Agent，
把每次 attempt 的文本、工具调用、token、延迟、估算成本落盘成 Lineage 可读的 JSON。

跑法（每个版本一个独立 venv）：
    python _lineage_pydantic_ai_worker.py --suite data/lineage_pydantic_ai_suite.json \
        --out reports/lineage_pydantic_ai_2026-12-21/attempts_v2.4.0.json \
        --label v2.4.0 --repeat 3 --model qwen-plus
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import time
from pathlib import Path

IN_PRICE = 0.8   # 元 / 百万 input token（qwen-plus 标准价，估算口径）
OUT_PRICE = 2.0  # 元 / 百万 output token


def get_member_discount(level: str) -> str:
    """查询会员折扣百分比。level 必须是：普通、银卡、金卡、黑金。返回折扣百分比的字符串，例如 "10" 表示减 10%。"""
    table = {"普通": 0, "银卡": 5, "金卡": 10, "黑金": 15}
    if level in table:
        return str(table[level])
    return "未知等级: " + str(level)


def get_product_price(sku: str) -> str:
    """查询商品原价（元）。sku 必须是：A1、B2、C3。返回价格字符串，例如 "199.0"。"""
    table = {"A1": "199.0", "B2": "299.0", "C3": "499.0"}
    if sku in table:
        return table[sku]
    return "未知商品: " + str(sku)


def get_stock(sku: str) -> str:
    """查询商品当前库存件数。sku 必须是：A1、B2、C3。返回整数库存字符串。"""
    table = {"A1": 12, "B2": 0, "C3": 5}
    if sku in table:
        return str(table[sku])
    return "未知商品: " + str(sku)


def calc_discount(price: float, percent: int) -> str:
    """计算折后价：price 是原价（元），percent 是折扣百分比（如 10 表示减 10%）。返回保留两位小数的金额字符串。"""
    return f"{float(price) * (100 - int(percent)) / 100:.2f}"


SYSTEM_PROMPT = (
    "你是一名严谨的电商导购助手。凡是需要价格、会员折扣、库存或计算结果的问题，"
    "必须先调用提供的工具，不得凭记忆编造；只有工具返回值能作为依据。"
    "按要求不要调用无关工具（例如无货时不要计算价格）。"
    "最终只输出用户要求的简短答案；金额保留两位小数。"
)


def _extract_tool_calls(messages) -> list[dict]:
    calls = []
    for msg in messages:
        for part in getattr(msg, "parts", []) or []:
            if getattr(part, "part_kind", "") == "tool-call":
                name = getattr(part, "tool_name", None) or getattr(part, "name", None) or ""
                try:
                    args = part.args_as_dict()
                except Exception:
                    raw = getattr(part, "args", {}) or {}
                    if isinstance(raw, str):
                        try:
                            args = json.loads(raw)
                        except Exception:
                            args = {"raw": raw}
                    else:
                        args = dict(raw) if isinstance(raw, dict) else {"raw": str(raw)}
                calls.append({"name": str(name), "arguments": args if isinstance(args, dict) else {"raw": args}})
    return calls


def _usage_fields(result) -> tuple[int, int, int, int]:
    u = getattr(result, "usage", None)
    if u is None:
        return 0, 0, 0, 0
    return (int(getattr(u, "input_tokens", 0) or 0), int(getattr(u, "output_tokens", 0) or 0),
            int(getattr(u, "requests", 0) or 0), int(getattr(u, "tool_calls", 0) or 0))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--suite", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--label", required=True)
    ap.add_argument("--repeat", type=int, default=3)
    ap.add_argument("--model", default="qwen-plus")
    ap.add_argument("--base-url", default="https://dashscope.aliyuncs.com/compatible-mode/v1")
    ap.add_argument("--limit-cases", type=int, default=0)
    args = ap.parse_args()

    api_key = os.environ.get("DASHSCOPE_API_KEY")
    if not api_key:
        print("缺少 DASHSCOPE_API_KEY", file=sys.stderr)
        return 2

    import pydantic_ai
    from pydantic_ai import Agent, ModelSettings
    from pydantic_ai.models.openai import OpenAIChatModel
    from pydantic_ai.providers.openai import OpenAIProvider

    version = getattr(pydantic_ai, "__version__", "unknown")
    suite = json.loads(Path(args.suite).read_text(encoding="utf-8-sig"))
    cases = suite.get("cases") or []
    if args.limit_cases:
        cases = cases[:args.limit_cases]
    model = OpenAIChatModel(args.model, provider=OpenAIProvider(base_url=args.base_url, api_key=api_key))
    agent = Agent(model, tools=[get_member_discount, get_product_price, get_stock, calc_discount],
                  system_prompt=SYSTEM_PROMPT, model_settings=ModelSettings(temperature=0.0))

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "agent": "pydantic/pydantic-ai",
        "label": args.label,
        "installed_version": version,
        "model": args.model,
        "suite_file": args.suite,
        "platform": platform.platform(),
        "python": sys.version.split()[0],
        "attempts": [],
    }
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    for repeat in range(1, args.repeat + 1):
        for case in cases:
            cid = str(case.get("id"))
            t0 = time.perf_counter()
            err = None
            text = ""
            tool_calls = []
            in_tok = out_tok = api_calls = 0
            try:
                result = agent.run_sync(str(case.get("input") or ""))
                text = str(getattr(result, "output", "") or "")
                tool_calls = _extract_tool_calls(result.all_messages())
                in_tok, out_tok, api_calls, _ = _usage_fields(result)
            except Exception as exc:  # 记录为 attempt.error，不中断整轮
                err = f"{type(exc).__name__}: {exc}"[:800]
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
            cost = round(in_tok * IN_PRICE / 1e6 + out_tok * OUT_PRICE / 1e6, 8)
            attempt = {
                "case_id": cid,
                "repeat": repeat,
                "text": text,
                "error": err,
                "tool_calls": tool_calls,
                "cost_cny": cost,
                "input_tokens": in_tok,
                "output_tokens": out_tok,
                "latency_ms": latency_ms,
                "api_calls": api_calls,
            }
            payload["attempts"].append(attempt)
            out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(f"[{args.label}] r{repeat} {cid} ok={err is None} tools={len(tool_calls)} "
                  f"tok={in_tok}/{out_tok} cost={cost:.6f} ms={latency_ms:.0f} out={text[:60]!r}"
                  + (f" ERR={err}" if err else ""), flush=True)
    print(f"done {args.label}: {len(payload['attempts'])} attempts", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())