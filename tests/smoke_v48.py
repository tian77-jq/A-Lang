"""v48：Lineage 套件区分度体检（suite_health）测试。

覆盖：
1) 天花板 + 题面点名工具 + 无负向断言 → 命中 ceiling_with_spoon_fed_prompts，给出可执行建议；
2) 去掉点名 + 有负向断言 + 有题未过 → has_headroom，不再乱开「去提示」药方；
3) Markdown 必须出现「套件区分度体检」，且不修改原套件；
4) 真实 hard 套件（pydantic-ai）体检：0% 点名工具、40% 负向断言。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from alang.lineage import lineage_audit, lineage_markdown  # noqa: E402

PASS = 0
FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print("✅ " + name)
    else:
        FAIL += 1
        print("❌ " + name + ((" — " + detail) if detail else ""))


def _attempts_spoon() -> list[dict]:
    return [
        {"case_id": "Q1", "repeat": 1, "text": "179.10", "tool_calls": [
            {"name": "get_product_price", "arguments": {"sku": "A1"}},
            {"name": "calc_discount", "arguments": {"price": 199.0, "percent": 10}}],
         "cost_cny": 0.001, "input_tokens": 1000, "output_tokens": 50, "latency_ms": 1000},
        {"case_id": "Q2", "repeat": 1, "text": "12", "tool_calls": [
            {"name": "get_stock", "arguments": {"sku": "A1"}}],
         "cost_cny": 0.001, "input_tokens": 1000, "output_tokens": 50, "latency_ms": 1000},
    ]


def main() -> int:
    # 1) 天花板 + 直给提示
    spoon_suite = {
        "cases": [
            {"id": "Q1", "input": "必须调用 calc_discount 算金卡买 A1 的到手价",
             "expect": {"contains": "179.1", "tool_called": "calc_discount",
                        "tool_arg": {"tool": "calc_discount", "key": "percent", "value": 10}}},
            {"id": "Q2", "input": "必须先调用 get_stock 查 A1 库存",
             "expect": {"contains": "12", "tool_called": "get_stock"}},
        ]
    }
    manifest = {
        "schema": "alang-lineage/1.0", "agent": "demo", "model": "m",
        "suite": spoon_suite,
        "versions": [
            {"label": "v1", "attempts": _attempts_spoon()},
            {"label": "v2", "attempts": _attempts_spoon()},
        ],
    }
    rep = lineage_audit(manifest)
    sh = rep.get("suite_health") or {}
    check("天花板套件输出 suite_health", bool(sh), str(rep.keys()))
    check("signal 判为 ceiling_with_spoon_fed_prompts", sh.get("signal") == "ceiling_with_spoon_fed_prompts", str(sh.get("signal")))
    check("点名工具 2/2 题", sh.get("signals", {}).get("cases_naming_tools") == 2, str(sh.get("signals")))
    check("点名工具 100%", sh.get("signals", {}).get("cases_naming_tools_pct") == 100.0, str(sh.get("signals")))
    check("负向断言 0 题", sh.get("signals", {}).get("negative_assertion_cases") == 0, str(sh.get("signals")))
    rec_ids = [r["id"] for r in sh.get("recommendations", [])]
    check("建议含 break_ceiling / remove_tool_hints / add_negative_discipline",
          {"break_ceiling", "remove_tool_hints", "add_negative_discipline"} <= set(rec_ids), str(rec_ids))
    md = lineage_markdown(rep)
    check("Markdown 含套件区分度体检", "## 套件区分度体检" in md)
    check("Markdown 含去提示建议", "去掉题面里的工具名" in md)
    check("体检不修改原套件", len(spoon_suite["cases"]) == 2 and "必须调用" in spoon_suite["cases"][0]["input"])

    # 2) 有区分度的套件：不应再开「去提示 / 加难」药方
    hard_suite = {
        "cases": [
            {"id": "H1", "input": "金卡会员买 A1 到手多少钱？",
             "expect": {"contains": "179.1", "tool_called": "calc_discount"},
             "tags": ["price"]},
            {"id": "H2", "input": "B2 没货的话只回答无货，别算钱",
             "expect": {"contains": "无货", "tool_called": "get_stock", "tool_not_called": "calc_discount"},
             "tags": ["negative", "stock"]},
        ]
    }
    a_good = [{"case_id": "H1", "repeat": 1, "text": "179.10", "tool_calls": [
        {"name": "calc_discount", "arguments": {"percent": 10}}], "cost_cny": 0.001,
        "input_tokens": 100, "output_tokens": 10, "latency_ms": 100},
        {"case_id": "H2", "repeat": 1, "text": "无货", "tool_calls": [
            {"name": "get_stock", "arguments": {"sku": "B2"}}], "cost_cny": 0.001,
            "input_tokens": 100, "output_tokens": 10, "latency_ms": 100}]
    a_bad = [dict(a_good[0]), {"case_id": "H2", "repeat": 1, "text": "284.05", "tool_calls": [
        {"name": "calc_discount", "arguments": {"percent": 5}}], "cost_cny": 0.001,
        "input_tokens": 100, "output_tokens": 10, "latency_ms": 100}]
    rep2 = lineage_audit({"schema": "alang-lineage/1.0", "agent": "demo", "model": "m",
                          "suite": hard_suite,
                          "versions": [{"label": "v1", "attempts": a_good}, {"label": "v2", "attempts": a_bad}]})
    sh2 = rep2.get("suite_health") or {}
    check("有区分度 → has_headroom", sh2.get("signal") == "has_headroom", str(sh2.get("signal")))
    check("点名工具 0 题", sh2.get("signals", {}).get("cases_naming_tools") == 0, str(sh2.get("signals")))
    check("负向断言 1/2 题", sh2.get("signals", {}).get("negative_assertion_cases") == 1, str(sh2.get("signals")))
    check("有区分度时不建议 break_ceiling", "break_ceiling" not in [r["id"] for r in sh2.get("recommendations", [])])
    check("有区分度时仍给观察说明", bool(sh2.get("observations")))

    # 3) 无套件时不崩
    rep3 = lineage_audit({"schema": "alang-lineage/1.0", "agent": "demo", "model": "m",
                          "versions": [{"label": "v1", "attempts": a_good}]})
    check("无套件 → suite_health 为 None", rep3.get("suite_health") is None)

    # 4) 真实 hard 套件静态体检
    real = ROOT / "data" / "lineage_pydantic_ai_suite_v2_hard.json"
    if real.is_file():
        suite = json.loads(real.read_text(encoding="utf-8-sig"))
        manifest_real = {"schema": "alang-lineage/1.0", "agent": "pydantic/pydantic-ai", "model": "qwen-plus",
                         "suite": suite,
                         "versions": [
                             {"label": "v1", "attempts": [
                                 {"case_id": c["id"], "repeat": 1, "text": "x", "tool_calls": []}
                                 for c in suite["cases"]]},
                             {"label": "v2", "attempts": [
                                 {"case_id": c["id"], "repeat": 1, "text": "x", "tool_calls": []}
                                 for c in suite["cases"]]}]}
        sh4 = lineage_audit(manifest_real).get("suite_health") or {}
        s4 = sh4.get("signals", {})
        check("真实 hard 套件 0% 点名工具", s4.get("cases_naming_tools_pct") == 0.0, str(s4))
        check("真实 hard 套件 50% 负向断言（5/10）", s4.get("negative_assertion_pct") == 50.0, str(s4))
        check("真实 hard 套件非天花板（因全错）", sh4.get("signal") == "has_headroom", str(sh4.get("signal")))

    print(f"\n{PASS} PASS / {FAIL} FAIL")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())