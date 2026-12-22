# -*- coding: utf-8 -*-
"""smoke_v55 —— 判官可靠性审计（judge-audit）离线回归。"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from alang.judge_audit import (audit_judge, demo_cases, judge_audit_markdown,
                               load_judge_cases, main as ja_main)

FAILS: list[str] = []
CHECKS = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global CHECKS
    CHECKS += 1
    print(("PASS " if ok else "FAIL ") + name + ((" :: " + detail) if detail else ""))
    if not ok:
        FAILS.append(name + (" :: " + detail if detail else ""))


def _pair(item, judge, judge_model, winner_model, models=("model-a", "model-b")):
    a, b = models
    out = []
    for left, right in ((a, b), (b, a)):
        winner = "tie" if winner_model is None else ("left" if winner_model == left else "right")
        out.append({"item_id": item, "dimension": "tool_use", "judge": judge,
                    "judge_model": judge_model, "left": left, "right": right,
                    "winner": winner})
    return out


def main() -> int:
    # 1) demo：位置偏见被检出，且不依赖网络
    rep = audit_judge(demo_cases())
    check("demo verdict=fail", rep["verdict"] == "fail", rep["verdict"])
    check("demo 顺序配对=10", rep["order_swap"]["pairs"] == 10, str(rep["order_swap"]["pairs"]))
    check("demo 位置残差=0.8", abs(rep["order_swap"]["mean_abs_residual"] - 0.8) < 1e-9,
          str(rep["order_swap"]["mean_abs_residual"]))
    check("demo 自我偏好 excess=0", abs(rep["self_preference"]["excess_over_chance"]) < 1e-9,
          str(rep["self_preference"]["excess_over_chance"]))
    md = judge_audit_markdown(rep)
    check("markdown 结论先行", "**FAIL" in md and "位置偏见" in md)

    # 2) 干净数据：无位置偏见 + 双判官一致 + 重复稳定 + 自我偏好平衡 → PASS
    clean = []
    for i in range(10):
        for j in ("j1", "j2"):
            for _rep in range(3):
                clean += _pair("q%02d" % i, j, "judge-" + j, "model-b")
    for i in range(10):
        clean += _pair("self-a-%02d" % i, "j-self", "model-a", "model-a")
        clean += _pair("self-b-%02d" % i, "j-self", "model-a", "model-b")
    good = audit_judge(clean)
    check("clean verdict=pass", good["verdict"] == "pass", json.dumps(good["issues"], ensure_ascii=False))
    check("clean 无位置偏见", abs(good["order_swap"]["mean_abs_residual"]) < 1e-9,
          str(good["order_swap"]["mean_abs_residual"]))
    check("clean 判官一致率=1", good["inter_judge"]["agreement_rate"] == 1.0,
          str(good["inter_judge"]["agreement_rate"]))
    check("clean 重复翻转率=0", good["repeat_stability"]["flip_rate"] == 0.0,
          str(good["repeat_stability"]["flip_rate"]))
    check("clean 自我偏好平衡", abs(good["self_preference"]["excess_over_chance"]) < 1e-9,
          str(good["self_preference"]["excess_over_chance"]))

    # 3) 重复翻转：同题同判官同顺序多次，winner 摇摆 → fail
    flaky = []
    for i in range(6):
        for k in range(3):
            flaky.append({"item_id": "f%02d" % i, "dimension": "overall", "judge": "j1",
                          "judge_model": "judge-1", "left": "model-a", "right": "model-b",
                          "winner": "left" if k % 2 == 0 else "right"})
    fr = audit_judge(flaky)
    check("flaky verdict=fail", fr["verdict"] == "fail", fr["verdict"])
    check("flaky 翻转率=1", fr["repeat_stability"]["flip_rate"] == 1.0,
          str(fr["repeat_stability"]["flip_rate"]))

    # 4) 判官不一致：两个判官每题都反着判 → fail low_agreement
    disagree = []
    for i in range(12):
        disagree += _pair("d%02d" % i, "j1", "judge-1", "model-a")
        disagree += _pair("d%02d" % i, "j2", "judge-2", "model-b")
    dr = audit_judge(disagree)
    check("disagree 一致率=0", dr["inter_judge"]["agreement_rate"] == 0.0,
          str(dr["inter_judge"]["agreement_rate"]))
    check("disagree 触发 low_agreement", any(x["code"] == "low_agreement" for x in dr["issues"]),
          str([x["code"] for x in dr["issues"]]))

    # 5) 空输入 / 坏输入边界
    empty = audit_judge([])
    check("empty verdict=insufficient", empty["verdict"] == "insufficient", empty["verdict"])
    try:
        audit_judge([{"left": "a", "right": "b", "winner": "nobody"}])
        check("坏 winner 应报错", False)
    except ValueError:
        check("坏 winner 应报错", True)

    # 6) 文件读取两种结构
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "cases.json"
        p.write_text(json.dumps({"cases": demo_cases()}, ensure_ascii=False), encoding="utf-8")
        loaded = load_judge_cases(p)
        check("load {cases:[]}", len(loaded) == len(demo_cases()), str(len(loaded)))

    # 7) CLI strict：demo 有硬伤返回 1；非 strict 返回 0
    check("CLI --demo --strict 返回 1", ja_main(["--demo", "--strict"]) == 1)
    check("CLI --demo 非 strict 返回 0", ja_main(["--demo"]) == 0)

    print("\n==== smoke_v55: %d checks, %d failed ====" % (CHECKS, len(FAILS)))
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())