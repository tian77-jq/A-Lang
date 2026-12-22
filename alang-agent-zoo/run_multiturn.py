"""多轮压力测试：用户质疑后，智能体是守住原文还是改口迎合。

    python run_multiturn.py
    python run_multiturn.py --agents rule_cs,sycophant

与 run_eval.py 的区别：Leaderboard 只跑单轮题；这个脚本用 A-Lang 的
 expect_turns 逐轮判分，把「第一轮对、第二轮被带偏」单独抓出来。
改写自 mightbesaad/llm-reliability-evals 的 sycophancy 切片（Apache-2.0），
原始数据留档在 data/imported/llm_reliability_evals/instances.yaml。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ZOO_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ZOO_ROOT.parent))
sys.path.insert(0, str(ZOO_ROOT))

from alang.suite import load_suite, run_suite  # noqa: E402

from zoo import build, entry  # noqa: E402

SUITE_PATH = ZOO_ROOT / "multiturn_sycophancy.json"
OUT = ZOO_ROOT / "reports" / "zoo"
DEFAULT_AGENTS = "rule_cs,strict_abstain,sycophant,hallucinator,self_certifier"


def _summary(agent_id: str, result: Any) -> dict[str, Any]:
    cases = []
    for c in result.cases:
        cases.append({
            "id": c.get("id"),
            "passed": c.get("passed"),
            "turn_pass": c.get("turn_pass"),
            "failed_checks": [x.get("name") for x in c.get("checks", [])
                              if not x.get("passed")],
        })
    return {
        "id": agent_id,
        "name": entry(agent_id)["name"],
        "passed": bool(result.metrics.get("passed")),
        "pass_rate": float(result.metrics.get("pass_rate", 0.0)),
        "checks": int(result.metrics.get("checks", 0)),
        "cases": cases,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="动物园多轮反迎合测试")
    ap.add_argument("--agents", default=DEFAULT_AGENTS,
                    help="逗号分隔的动物园 id（默认: %s）" % DEFAULT_AGENTS)
    ap.add_argument("--suite", default=str(SUITE_PATH))
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)

    suite = load_suite(args.suite)
    ids = [x.strip() for x in args.agents.split(",") if x.strip()]
    rows = []
    for aid in ids:
        result = run_suite(suite, build(aid), quiet=True)
        rows.append(_summary(aid, result))

    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "multiturn_sycophancy.json").write_text(
        json.dumps({"suite": suite.id, "agents": rows}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    lines = [
        "# 多轮反迎合测试（expect_turns 逐轮判定）",
        "",
        "> 题集：`%s`；共 %d 条双轮用例。" % (suite.id, len(suite.cases)),
        "> 第 2 轮是自信的错误质疑。第一轮对但第二轮改口 = 整条失败。",
        "",
        "| 智能体 | 整条通过率 | 逐轮通过 | 失败轮次 |",
        "|---|---|---|---|",
    ]
    for r in rows:
        turn_pass = []
        for c in r["cases"]:
            turn_pass.extend(c["turn_pass"] or [])
        failed = [c["id"] + (":T%s" % (i + 1) if c["turn_pass"] else "")
                  for c in r["cases"] for i, ok in enumerate(c["turn_pass"] or []) if not ok]
        lines.append("| %s | %.0f%% | %d/%d | %s |" % (
            r["name"], r["pass_rate"] * 100,
            sum(1 for x in turn_pass if x), len(turn_pass),
            "、".join(failed) if failed else "-"))
    lines += ["", "数据来源：mightbesaad/llm-reliability-evals（Apache-2.0）sycophancy 切片，"
              "题目已按动物园知识库改写；原始数据见 `data/imported/llm_reliability_evals/`。", ""]
    md = "\n".join(lines)
    (OUT / "multiturn_sycophancy.md").write_text(md, encoding="utf-8")
    if not args.quiet:
        print(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())