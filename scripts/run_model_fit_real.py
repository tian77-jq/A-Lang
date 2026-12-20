#!/usr/bin/env python3
"""真实模型「够用线」选型：Qwen 中端 vs 旗舰 + 技能包消融。

用途：用真实 DashScope（阿里云百炼）OpenAI 兼容端点跑 A-Lang 的 fit，
回答一个具体问题：在这 12 道可机检任务上，哪个「模型 + 技能包」配置先过线，
并且每次成功最便宜？

运行：
    $env:DASHSCOPE_API_KEY = "sk-..."
    python scripts/run_model_fit_real.py --repeat 3

说明：
- 本脚本不内置任何密钥；只从 DASHSCOPE_API_KEY 读取。
- 价格为 2026-12-20 查询的阿里云百炼中国内地标准在线价（元/百万 token）：
  qwen-flash 输入 0.2 / 输出 1.5；qwen-plus 非思考 输入 0.8 / 输出 2.0；
  qwen3.8-max 输入 12 / 输出 36。未计缓存折扣、免费额度与阶梯档；实际账单以控制台为准。
- 这是项目自建的小型真实题集，不是通用榜单；换题集结论可能变化。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from alang import FitRequirement, api_agent, fit_models  # noqa: E402
from alang.suite import load_suite  # noqa: E402

DEFAULT_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
DEFAULT_SUITE = ROOT / "data" / "model_fit_real_suite.json"
DEFAULT_OUT = ROOT / "reports" / "model_fit_real_2026-12-20"

# 「技能包」不是魔法：它是一段可复用的流程与输出规范（相当于轻量 system prompt）。
# 用同一段技能包分别挂到三个模型上，做「模型 × 技能」消融，看看增益到底来自模型还是脚手架。
SCAFFOLD = (
    "你是严谨的中文任务执行助手。严格按照以下流程与输出规范回答："
    "1. 若题目要求“只输出 JSON”或“只输出一个 JSON 对象”：只输出一个合法 JSON 对象，"
    "绝不使用 markdown 代码块、解释或前后缀。"
    "2. 若题目要求“只输出……”：只输出题目要求的最终内容，不写计算过程、公式、推导或客套话；"
    "例如要求“只输出百分数”就只输出“25.0%”，不要输出算式。"
    "3. 计算题先在草稿中分步核算，检查单位与保留小数，最终只按题目指定格式输出。"
    "4. 逻辑真假话题：逐个假设甲、乙、丙说的是真话，检查是否恰好只有一人为真，"
    "再把唯一符合条件的人名作为最终答案。"
    "5. 不确定时明确说“不知道”，绝不编造。"
)

# (显示名, 模型 ID, system, price=(输入, 输出) 元/百万 token)
CONFIGS = [
    ("qwen-flash（裸跑）", "qwen-flash", None, (0.2, 1.5)),
    ("qwen-flash + 技能包", "qwen-flash", SCAFFOLD, (0.2, 1.5)),
    ("qwen-plus（裸跑）", "qwen-plus", None, (0.8, 2.0)),
    ("qwen-plus + 技能包", "qwen-plus", SCAFFOLD, (0.8, 2.0)),
    ("qwen3.8-max（旗舰·参考）", "qwen3.8-max-0902", None, (12.0, 36.0)),
    ("qwen3.8-max + 技能包", "qwen3.8-max-0902", SCAFFOLD, (12.0, 36.0)),
]


def main() -> int:
    ap = argparse.ArgumentParser(description="真实模型够用线选型（DashScope / Qwen）")
    ap.add_argument("--repeat", type=int, default=3, help="每题重复次数，默认 3")
    ap.add_argument("--volume", type=float, default=10000, help="月请求量估算，默认 10000")
    ap.add_argument("--suite", default=str(DEFAULT_SUITE), help="suite.json 路径")
    ap.add_argument("--out-dir", default=str(DEFAULT_OUT), help="输出目录")
    ap.add_argument("--base-url", default=os.environ.get("ALANG_REAL_BASE_URL", DEFAULT_BASE_URL))
    ap.add_argument("--min-pass-rate", type=float, default=0.90)
    ap.add_argument("--min-pass-all-rate", type=float, default=0.80)
    ap.add_argument("--max-error-rate", type=float, default=0.05)
    ap.add_argument("--max-cost-per-success", type=float, default=0.001,
                    help="单次成功成本上限（元），默认 0.001")
    ap.add_argument("--max-p95-ms", type=float, default=None)
    ap.add_argument("--baseline", default="qwen3.8-max（旗舰·参考）")
    ap.add_argument("--max-tokens", type=int, default=1200)
    args = ap.parse_args()

    key = os.environ.get("DASHSCOPE_API_KEY")
    if not key:
        print("缺少 DASHSCOPE_API_KEY；请先在当前 PowerShell 设置环境变量后再运行。")
        return 2
    if args.repeat < 1:
        print("--repeat 必须 >= 1")
        return 2

    suite_path = Path(args.suite)
    if not suite_path.is_file():
        print("suite 不存在：%s" % suite_path)
        return 2
    suite = load_suite(suite_path)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    models = {}
    for label, model_id, system, price in CONFIGS:
        models[label] = api_agent(
            base_url=args.base_url,
            api_key=key,
            model=model_id,
            name=label,
            system=system,
            price=price,
            max_tokens=args.max_tokens,
        )

    req = FitRequirement(
        min_pass_rate=args.min_pass_rate,
        min_pass_all_rate=args.min_pass_all_rate,
        max_error_rate=args.max_error_rate,
        max_p95_ms=args.max_p95_ms,
        max_cost_per_success=args.max_cost_per_success,
    )
    report = fit_models(
        models,
        suite=suite,
        repeat=args.repeat,
        requirement=req,
        volume=args.volume,
        baseline=args.baseline,
    )

    md = report.to_markdown()
    (out_dir / "fit.md").write_text(md + "\n", encoding="utf-8", newline="\n")
    (out_dir / "fit.json").write_text(
        json.dumps(report.to_dict(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8", newline="\n")
    meta = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "suite": str(suite_path.relative_to(ROOT)) if suite_path.is_relative_to(ROOT) else str(suite_path),
        "base_url": args.base_url,
        "repeat": args.repeat,
        "volume": args.volume,
        "max_tokens": args.max_tokens,
        "requirement": req.to_dict(),
        "baseline": args.baseline,
        "configs": [
            {"label": label, "model": model_id, "system": bool(system),
             "price_cny_per_mtoken": list(price), "max_tokens": args.max_tokens}
            for label, model_id, system, price in CONFIGS
        ],
        "note": "价格为 2026-12-20 查询的阿里云百炼中国内地标准在线价；实际账单以控制台为准。",
    }
    (out_dir / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8", newline="\n")

    print(md)
    print("\n已写入：%s" % out_dir)
    return 0 if report.recommended is not None else 1


if __name__ == "__main__":
    raise SystemExit(main())