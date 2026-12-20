"""用真实 qwen-plus 调用生成一份 A-Lang trace，用于 alang pulse 的示例报告。

这是可复现脚本，不是合成数据：每次调用都会记录真实 latency / token / cost。
需要环境变量 DASHSCOPE_API_KEY（百炼 OpenAI 兼容入口）。

用法：
    python -X utf8 scripts/run_pulse_demo_trace.py \\
        --out reports/pulse_real_2026-12-20/trace.jsonl --repeat 2
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from alang import api_agent, tracer  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--suite", default=str(ROOT / "data" / "model_fit_real_suite.json"))
    ap.add_argument("--out", default=str(ROOT / "reports" / "pulse_real_2026-12-20" / "trace.jsonl"))
    ap.add_argument("--model", default="qwen-plus")
    ap.add_argument("--repeat", type=int, default=2, help="把题集循环几次（12 题 × 2 = 24 条 trace）")
    ap.add_argument("--price", default="0.8,2.0", help="输入价,输出价（元/百万 token）")
    ap.add_argument("--max-tokens", type=int, default=800)
    ap.add_argument("--limit", type=int, default=12, help="只取题集前 N 题")
    args = ap.parse_args()

    key = os.environ.get("DASHSCOPE_API_KEY")
    if not key:
        print("缺少环境变量 DASHSCOPE_API_KEY，无法生成真实 trace", file=sys.stderr)
        return 2
    try:
        pin, pout = (float(x) for x in args.price.split(","))
    except ValueError:
        print("--price 需要 '输入价,输出价' 两个数字", file=sys.stderr)
        return 2

    suite = json.loads(Path(args.suite).read_text(encoding="utf-8"))
    cases = suite.get("cases") or []
    if not cases:
        print("题集没有 cases", file=sys.stderr)
        return 2
    cases = cases[:max(1, args.limit)]
    plan = cases * max(1, args.repeat)

    agent = api_agent(
        base_url=os.environ.get("DASHSCOPE_BASE_URL",
                                "https://dashscope.aliyuncs.com/compatible-mode/v1"),
        api_key=key, model=args.model, name=args.model,
        price=(pin, pout), max_tokens=args.max_tokens, timeout=60.0,
    )

    tracer.clear()
    rows = []
    t0 = time.time()
    for i, case in enumerate(plan, 1):
        tracer.reset_trace()          # 每次 ask 单独一条 trace，便于按请求看健康度
        ans = agent.ask(case["input"])
        rows.append({"i": i, "id": case.get("id"), "decision": ans.decision,
                     "latency_ms": ans.latency_ms, "cost": ans.cost,
                     "tokens": ans.total_tokens, "error": ans.error})
        time.sleep(0.05)              # 温和限速，避免触发限流
        if i % 4 == 0 or i == len(plan):
            print("进度 %d/%d  最近一次 latency=%.0fms cost=%s"
                  % (i, len(plan), ans.latency_ms or 0, ans.cost), flush=True)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    tracer.flush(out)
    spans = tracer.export()
    meta = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "model": args.model,
        "base_url": os.environ.get("DASHSCOPE_BASE_URL",
                                   "https://dashscope.aliyuncs.com/compatible-mode/v1"),
        "suite": str(Path(args.suite).relative_to(ROOT)).replace("\\", "/"),
        "repeat": args.repeat,
        "calls": len(plan),
        "spans": len(spans),
        "errors": sum(1 for r in rows if r["decision"] == "ERROR"),
        "total_cost_cny": round(sum((r["cost"] or 0.0) for r in rows), 6),
        "wall_seconds": round(time.time() - t0, 1),
        "note": "真实 qwen-plus 调用；每题循环 repeat 次，每次 ask 单独一条 trace。",
    }
    meta_path = out.with_name("trace_meta.json")
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
                         encoding="utf-8", newline="\n")
    print(json.dumps(meta, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())