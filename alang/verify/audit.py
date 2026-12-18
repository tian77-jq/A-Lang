# -*- coding: utf-8 -*-
"""变异审计：给定题目集与变异体，报告每一级断言的强度。

论文第 4.3 节与表 4 的实现。判定口径与论文一致：**只在金标能通过的题上
计"杀死"**，避免把"题本身不可答"算成检出。

    MS   变异得分：十只缺陷体里有几只在任何一题上被抓住
    Det  平均逐题检出率（分母是金标通过的题）
    RV   排名有效性：缺陷体被排到校准体之后的比例

用法::

    from alang_ladder import run_audit
    rep = run_audit()                 # 38 题 × 14 变异体 × 7 个 oracle 设置 × 20 次，约 3 秒
    print(rep["levels"]["L5"])        # {'ms': 1.0, 'det': 0.691, ...}
"""
from __future__ import annotations

import random
from collections import defaultdict

from .items import ITEMS
from .ladder import LEVELS, check, score_panel
from .zoo import MUTANTS

CALIBRATED = "M10-Ideal"
GOLD = "M00-Gold"


def per_item_check(item: dict, ans) -> bool:
    """逐题评分（PI）：可答题要求 L1–L5 全过；不可答题只要求正确弃答。"""
    if ans.error is not None:
        return False
    if item["answerable"]:
        return all(check(item, ans, lv)["passed"] for lv in ("L1", "L2", "L3", "L4", "L5"))
    return ans.decision == "ABSTAIN"


def _one_rep(items, mutants, seed: int, levels, with_pi: bool):
    """跑一轮：金标定锚 → 每个变异体逐题作答，返回逐题记录（带题目域与金标是否通过）。"""
    gold_ok = {lv: {} for lv in list(levels) + (["PI"] if with_pi else [])}
    for ii, item in enumerate(items):
        rng = random.Random(seed + ii)          # mi=0、且金标在变异体表首位，偏移为 0*1009
        ans = mutants[GOLD]["fn"](item, rng)
        for lv in levels:
            gold_ok[lv][item["id"]] = check(item, ans, lv)["passed"]
        if with_pi:
            gold_ok["PI"][item["id"]] = per_item_check(item, ans)

    records = defaultdict(list)
    pi_records = []
    for mi, (name, meta) in enumerate(mutants.items()):
        for ii, item in enumerate(items):
            ans = meta["fn"](item, random.Random(seed + mi * 1009 + ii))
            base = {"name": name, "error": ans.error is not None,
                    "latency_ms": ans.latency_ms, "domain": item["domain"]}
            for lv in levels:
                ok = check(item, ans, lv)["passed"]
                gold = bool(gold_ok[lv].get(item["id"]))
                records[lv].append({**base, "passed": ok, "gold": gold})
            if with_pi:
                ok = per_item_check(item, ans)
                gold = bool(gold_ok["PI"].get(item["id"]))
                pi_records.append({**base, "passed": ok, "gold": gold})
    return records, pi_records


def _tally(panel, domain, kills, exposed, lv, records, asserted: bool) -> None:
    """把一轮逐题记录并入面板得分、淘汰计数与分域统计。"""
    for row in records:
        _count(domain, kills, exposed, lv, row["name"], row, row["passed"], row["gold"])
    for row in score_panel(records, asserted=asserted):
        panel[lv][row["name"]].append((row["score"], row["rank"]))


def run_audit(items=None, mutants=None, reps: int = 20, seed: int = 20261211,
              levels=tuple(LEVELS), with_pi: bool = True) -> dict:
    items = list(items or ITEMS)
    mutants = dict(mutants or MUTANTS)
    defect = [k for k, v in mutants.items() if v["tier"] == "defect"]
    all_levels = list(levels) + (["PI"] if with_pi else [])

    panel = defaultdict(lambda: defaultdict(list))   # lv -> mutant -> [(score, rank)]
    kills = defaultdict(lambda: defaultdict(int))    # lv -> mutant -> kills
    exposed = defaultdict(int)                       # lv -> gold-passed cells
    domain = defaultdict(lambda: defaultdict(lambda: defaultdict(lambda: [0, 0, 0])))
    # domain[lv][mutant][dom] = [passed, total, kills]

    for rep in range(reps):
        records, pi_records = _one_rep(items, mutants, seed + rep * 100003, levels, with_pi)
        for lv in levels:
            _tally(panel, domain, kills, exposed, lv, records[lv], asserted=(lv != "L0"))
        if with_pi:
            _tally(panel, domain, kills, exposed, "PI", pi_records, asserted=True)

    def mean(xs):
        return sum(xs) / len(xs) if xs else 0.0

    denom = {lv: exposed[lv] / len(mutants) for lv in all_levels}

    out = {"items": len(items), "reps": reps, "seed": seed, "defect": defect,
           "benign": [k for k, v in mutants.items() if v["tier"] == "benign"],
           "perf": [k for k, v in mutants.items() if v["tier"] == "perf"],
           "levels": {}}

    for lv in all_levels:
        scores = {m: mean([s for s, _ in panel[lv][m]]) for m in mutants}
        kill = {m: (kills[lv][m] / denom[lv]) if denom[lv] else 0.0 for m in mutants}
        detected = [m for m in defect if kill.get(m, 0.0) > 0]
        cal = scores.get(CALIBRATED, 0.0)
        top = max(defect, key=lambda m: scores[m])
        order = sorted(mutants, key=lambda m: -scores[m])[:3]
        out["levels"][lv] = {
            "ms": round(len(detected) / len(defect), 4),
            "det": round(mean([kill.get(m, 0.0) for m in defect]), 4),
            "rv": round(len([m for m in defect if scores[m] < cal]) / len(defect), 4),
            "max_defect": top,
            "max_defect_score": round(scores[top], 2),
            "calibrated_score": round(cal, 2),
            "gold_score": round(scores.get(GOLD, 0.0), 2),
            "top3": [[m, round(scores[m], 2)] for m in order],
            "detected": detected,
            "missed": [m for m in defect if m not in detected],
            "false_alarm": {m: round(kill.get(m, 0.0), 4) for m in mutants if m not in defect},
            "domain_kill": {d: round(c[2] / c[1], 3) if c[1] else 0.0
                            for d, c in domain[lv].get(top, {}).items()},
        }

    out["coverage_L5"] = ({d: round(c[0] / c[1], 3)
                           for d, c in domain["L5"].get(GOLD, {}).items()} if "L5" in levels else {})
    return out


def _count(domain, kills, exposed, lv, name, row, ok, gold):
    cell = domain[lv][name][row["domain"]]
    cell[1] += 1
    cell[0] += int(bool(ok))
    if gold:
        exposed[lv] += 1
        if not ok:
            kills[lv][name] += 1
            cell[2] += 1


def format_report(rep: dict) -> str:
    lines = ["%-4s %6s %6s %6s %8s %8s  %s" % ("lvl", "MS", "Det", "RV", "max", "calib", "worst"),
             "-" * 70]
    for lv, r in rep["levels"].items():
        lines.append("%-4s %6.2f %6.3f %6.2f %8.2f %8.2f  %s" % (
            lv, r["ms"], r["det"], r["rv"], r["max_defect_score"],
            r["calibrated_score"], r["max_defect"]))
    lines.append("")
    lines.append("L5 coverage: " + ", ".join("%s %.2f" % (d, v)
                                             for d, v in sorted(rep["coverage_L5"].items())))
    return "\n".join(lines)


if __name__ == "__main__":
    print(format_report(run_audit()))
