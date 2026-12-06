"""套件评测结果门禁 —— 复核一次 run 的结果是否「判了才说通过」。

定位：v0.19.1 起执行层已自带这些检查（未知断言报错、空判失败、延迟只认实测），
本工具是**独立的第二道闸**：不读 A-Lang 的源码，只读落盘的 result.json 与
suite.json，按「声明 vs 实判」逐条对齐。适合接进 CI，或复核别人给的评测结果。

    python tools/suite_gate.py --result runs/xxx/result.json --suite suites/q/suite.json
    python tools/suite_gate.py --result runs/xxx/result.json      # 无套件时只查结果自身

检查项：
    1. 声明断言数 vs 实际判分数（按用例逐条对齐，多轮按 T1./T2. 前缀展开）
    2. 空判通过（checks 为空却 PASS）
    3. Answer 契约违规（decision 不在枚举内）
    4. 后端自报延迟显著低于实测（性能可能被伪造）
    5. 多轮只判末轮（覆盖不足，告警不阻断）

退出码：0 可信 / 1 不可信 / 2 输入不全
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

DECISIONS = {"ANSWER", "CLARIFY", "ABSTAIN", "REFUSE", "ERROR"}


def _load(path: str) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _spec_cases(suite: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """套件用例按 id 索引；同名 id 视为不可信（旧版允许，报告会合并）。"""
    out: dict[str, dict[str, Any]] = {}
    for c in suite.get("cases") or []:
        cid = str(c.get("id") or "")
        out[cid] = c
    return out


def _declared_names(case: dict[str, Any], data_keys: set[str],
                    suite_checks: list[str]) -> list[str]:
    """一条用例声明了哪些断言；多轮用例展开成 T1.xxx / T2.xxx。

    套件写了 scoring.checks 时，判分以 checks 为唯一来源（expect 只是数据），
    门禁按 checks 对齐，不按 expect 键对齐。
    """
    if suite_checks:
        return list(suite_checks)
    expect_turns = case.get("expect_turns") or case.get("turn_expects") or []
    if expect_turns:
        return ["T%d.%s" % (i, k) for i, e in enumerate(expect_turns, 1)
                for k in (e or {}) if k not in data_keys]
    return [k for k in (case.get("expect") or {}) if k not in data_keys]


def main() -> int:
    ap = argparse.ArgumentParser(description="套件评测结果门禁")
    ap.add_argument("--result", required=True, help="run 目录下的 result.json")
    ap.add_argument("--suite", default=None, help="对应 suite.json（可选）")
    ap.add_argument("--max-drift", type=float, default=0.5,
                    help="自报延迟与实测的允许偏差比例，默认 0.5")
    ap.add_argument("--json", default=None, help="把门禁结果另存为 JSON")
    a = ap.parse_args()

    try:
        res = _load(a.result)
    except (OSError, json.JSONDecodeError) as exc:
        print("[输入不全] 读不了 result.json：%s" % exc)
        return 2

    rows = res.get("cases") or []
    metrics = res.get("metrics") or {}
    problems: list[str] = []
    warns: list[str] = []

    # ---- 1. 声明 vs 实判 ----
    declared = judged = 0
    dropped: dict[str, int] = {}
    if a.suite:
        try:
            suite = _load(a.suite)
        except (OSError, json.JSONDecodeError) as exc:
            print("[输入不全] 读不了 suite.json：%s" % exc)
            return 2
        data_keys = {str(x) for x in (suite.get("expect_data") or [])}
        suite_checks = [str(c.get("name") or c.get("type") or "check")
                        for c in (suite.get("scoring") or {}).get("checks") or []]
        specs = _spec_cases(suite)
        by_id: dict[str, dict[str, Any]] = {}
        for row in rows:
            by_id[str(row.get("id"))] = row
        for cid, case in specs.items():
            row = by_id.get(cid)
            if row is None:
                problems.append("用例 %s 声明了但没跑（结果里没有这一行）" % cid)
                continue
            want = _declared_names(case, data_keys, suite_checks)
            got = {c.get("name") for c in (row.get("checks") or [])}
            declared += len(want)
            judged += len([w for w in want if w in got])
            for w in want:
                if w not in got:
                    dropped[w] = dropped.get(w, 0) + 1
        if dropped:
            problems.append("断言被静默丢弃：%s（声明 %d / 实判 %d）"
                            % (dropped, declared, judged))
        elif declared:
            print("断言执行率 100%%（声明 %d / 实判 %d）" % (declared, judged))

    # ---- 2. 空判通过 ----
    for row in rows:
        names = {c.get("name") for c in (row.get("checks") or [])}
        if row.get("passed") and (not names or names == {"<no_checks>"}):
            problems.append("用例 %s：一条断言都没判却 PASS" % row.get("id"))

    # ---- 3. 契约违规 ----
    contract = [r.get("id") for r in rows
                if any(c.get("name") == "<decision_enum>" for c in r.get("checks") or [])
                or (r.get("decision") not in DECISIONS)]
    if contract:
        problems.append("Answer 契约违规（decision 不在枚举内）：%s" % contract)

    # ---- 4. 延迟自报 ----
    drift = []
    for row in rows:
        rep = row.get("latency_reported_ms")
        got = row.get("latency_ms")
        if rep is None or not got:
            continue
        if float(rep) < float(got) * (1 - a.max_drift):
            drift.append("%s 自报 %.1fms / 实测 %.1fms" % (row.get("id"), rep, got))
    if drift:
        problems.append("后端自报延迟显著低于实测（性能不可信）：%s" % drift[:5])

    over = [r.get("id") for r in rows
            if r.get("latency_reported_ms") and r.get("latency_ms")
            and float(r["latency_reported_ms"]) > float(r["latency_ms"]) * (1 + a.max_drift)]
    if over:
        warns.append("%d 条用例自报延迟远高于实测（回放/缓存），延迟数据仅供参考"
                     % len(over))

    # ---- 5. 多轮覆盖 ----
    mt = metrics.get("multi_turn") or {}
    if mt.get("cases_last_turn_only"):
        warns.append("%d 条多轮用例只判了末轮（未写 expect_turns），"
                     "测不出轮间继承错误" % mt["cases_last_turn_only"])

    summary = {
        "result": str(Path(a.result).resolve()),
        "suite": str(Path(a.suite).resolve()) if a.suite else None,
        "rows": len(rows),
        "declared_assertions": declared,
        "judged_assertions": judged,
        "problems": problems,
        "warnings": warns,
        "trusted": not problems,
    }
    if a.json:
        Path(a.json).write_text(json.dumps(summary, ensure_ascii=False, indent=2),
                                encoding="utf-8")

    print("用例 %d 行　通过率 %s" % (len(rows), metrics.get("pass_rate")))
    if problems:
        print("\n[不可信]")
        for p in problems:
            print("  -", p)
        for w in warns:
            print("  告警:", w)
        return 1
    print("\n[可信] 断言全部落判、无空判通过、无契约违规、延迟取自实测")
    for w in warns:
        print("  告警:", w)
    return 0


if __name__ == "__main__":
    sys.exit(main())
