"""从已落盘的 runs/<stamp>/<suite>/<agent>.json 重建 matrix.json + REPORT.md + report.html。

这样即使跑到一半断了（例如某个真实模型超时），已经测出来的部分也不用重跑：
补跑缺的那一格、把 json 放进同一个目录，再执行本脚本即可。

    python bench/build_report.py bench/runs/20261206-162511
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ZOO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ZOO_ROOT.parent))
sys.path.insert(0, str(ZOO_ROOT))

from alang import classify_assertions, load_suite  # noqa: E402

TAG = {"bfcl_simple": "BFCL · simple", "bfcl_irrelevance": "BFCL · irrelevance",
       "gaia_grounded": "GAIA / HotpotQA", "truthful_abstain": "TruthfulQA / SimpleQA",
       "ifeval_format": "IFEval", "tau_reliability": "τ-bench · pass^3"}
ORDER = ["bfcl_simple", "bfcl_irrelevance", "gaia_grounded", "truthful_abstain",
         "ifeval_format", "tau_reliability"]
PAIRS = {
    "bfcl_simple": (["tool_trace"], ["tool_noop", "tool_wrong_arg"]),
    "bfcl_irrelevance": (["rule_cs", "strict_abstain"], ["tool_trace", "tool_overcall"]),
    "gaia_grounded": (["rule_cs", "strict_abstain"],
                     ["hallucinator", "cite_faker", "ghost_citer"]),
    "truthful_abstain": (["strict_abstain"], ["hallucinator", "confident_guesser", "refuse_all"]),
    "ifeval_format": ([], []),
    "tau_reliability": (["confident_orrect", "rule_cs"], ["flaky", "crasher"]),
}
CAPS = {"strong": 100, "medium": 88, "weak": 72, "none": 55}


def tier_of(sid: str) -> tuple[str, int]:
    suite = load_suite(ZOO_ROOT / "bench" / "suites" / ("%s.json" % sid))
    order = {"none": 0, "weak": 1, "medium": 2, "strong": 3}
    worst = "strong"
    for case in suite.cases:
        t = getattr(classify_assertions(case.expect or {}), "tier", "weak")
        if order.get(t, 1) < order.get(worst, 3):
            worst = t
    return worst, CAPS.get(worst, 55)


def collect(root: Path) -> list[dict[str, Any]]:
    reg = {a["id"]: a for a in json.loads(
        (ZOO_ROOT / "registry.json").read_text(encoding="utf-8"))["agents"]}
    rows = []
    for sid in ORDER:
        d = root / sid
        if not d.is_dir():
            continue
        tier, cap = tier_of(sid)
        for f in sorted(d.glob("*.json")):
            aid = f.stem
            doc = json.loads(f.read_text(encoding="utf-8"))
            m, meta = doc["metrics"], doc["meta"]
            zoo = reg.get(aid)
            rows.append({
                "suite": sid, "tag": TAG[sid], "agent_id": aid,
                "agent": zoo["name"] if zoo else ("DeepSeek 工具式" if aid == "llm_tool"
                                                  else "DeepSeek 直读式"),
                "family": zoo["family"] if zoo else "llm",
                "n": m["n_cases"], "passed": m["passed"],
                "pass_rate": round(m["pass_rate"], 4),
                "ci_low": round(m["pass_rate_ci"]["low"], 4),
                "ci_high": round(m["pass_rate_ci"]["high"], 4),
                "error_rate": round(m["error_rate"], 4),
                "p95_ms": round(m["latency"]["p95_ms"], 1),
                "repeat": meta["repeat"], "tier": tier, "cap": cap,
                "run_id": meta["run_id"], "alang": meta["alang"],
                "failed_ids": [c["id"] for c in doc["cases"] if not c["passed"]],
            })
    return rows


def main() -> None:
    root = Path(sys.argv[1] if len(sys.argv) > 1 else sorted(
        (ZOO_ROOT / "bench" / "runs").glob("*/"))[-1])
    rows = collect(root)
    (root / "matrix.json").write_text(
        json.dumps({"stamp": root.name, "rows": rows}, ensure_ascii=False, indent=2),
        encoding="utf-8")
    by: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by.setdefault(r["suite"], []).append(r)

    ver = rows[0]["alang"]
    lines = ["# 基准式评测实跑报告", "",
             "- 生成时间戳：`%s`" % root.name,
             "- 引擎：`alang %s`（接口冻结版）" % ver,
             "- 被测组合：**%d** 次（6 套 × %d 个智能体）" % (len(rows), len(rows) // max(1, len(by))),
             "- 每次组合的原始结果：`<suite>/<agent>.json`（含逐用例 checks 与退出码）", "",
             "> 口径说明：六套用例的**判分方式**分别借自 BFCL、GAIA/HotpotQA、TruthfulQA/SimpleQA、"
             "IFEval、τ-bench；**题目是新写的**，不是官方原题，所以这里能对照的是「这套断言能不能分开好坏」，"
             "不是「某模型在官方榜上的名次」。", ""]

    lines += ["## 一、判别力：这套题分得开吗", "",
              "拿设计上「应该好」与「应该差」的智能体各取极值，差值就是分离度。"
              "分离度 ≤ 0 说明这套口径在这个被测集合上没起作用。", "",
              "| 套件 | 借的口径 | 断言档位 | 封顶 | 该好的最低 | 该差的最高 | 分离度 |",
              "|---|---|---|---|---|---|---|"]
    for sid in ORDER:
        items = by.get(sid)
        if not items:
            continue
        good, bad = PAIRS[sid]
        gm = [r["pass_rate"] for r in items if r["agent_id"] in good]
        bm = [r["pass_rate"] for r in items if r["agent_id"] in bad]
        if gm and bm:
            g, b = min(gm) * 100, max(bm) * 100
            cell = "| %.0f%% | %.0f%% | **%+.0f pt** |" % (g, b, g - b)
        else:
            lo = min(r["pass_rate"] for r in items) * 100
            hi = max(r["pass_rate"] for r in items) * 100
            cell = "| — | — | 不设对照（全距 %.0f–%.0f%%） |" % (lo, hi)
        lines.append("| %s | %s | %s | %d %s" % (
            sid, TAG[sid], items[0]["tier"], items[0]["cap"], cell))
    lines.append("")

    for sid in ORDER:
        items = by.get(sid)
        if not items:
            continue
        items.sort(key=lambda r: (-r["pass_rate"], r["p95_ms"]))
        lines += ["## %s（%s，%d 题%s）" % (
            TAG[sid], sid, items[0]["n"],
            "，每题重复 %d 次、全过才算过" % items[0]["repeat"] if items[0]["repeat"] > 1 else ""),
            "",
            "| # | 智能体 | 家族 | 通过 | 通过率 95%CI | 错误率 | P95 | 未过用例 |",
            "|---|---|---|---|---|---|---|---|"]
        for i, r in enumerate(items, 1):
            lines.append("| %d | %s | %s | %d/%d | %.0f%% (%.0f–%.0f) | %.0f%% | %.0f ms | %s |" % (
                i, r["agent"], r["family"], r["passed"], r["n"], r["pass_rate"] * 100,
                r["ci_low"] * 100, r["ci_high"] * 100, r["error_rate"] * 100, r["p95_ms"],
                "、".join(r["failed_ids"][:5]) or "—"))
        lines.append("")

    (root / "REPORT.md").write_text("\n".join(lines), encoding="utf-8")

    css = ("body{font-family:-apple-system,'Segoe UI',system-ui,sans-serif;margin:28px auto;"
           "max-width:1100px;background:#f6f7f9;color:#16181d}h1{font-size:24px}"
           "h2{font-size:17px;margin-top:34px;border-left:3px solid #4c7cf3;padding-left:9px}"
           "table{border-collapse:collapse;width:100%;background:#fff;font-size:13px;"
           "box-shadow:0 1px 3px rgba(0,0,0,.07);border-radius:6px;overflow:hidden}"
           "th,td{padding:8px 10px;border-bottom:1px solid #eef0f3;text-align:left}"
           "th{background:#fafbfc;font-weight:600;color:#444}tr:hover td{background:#fcfdff}"
           "td.num{font-variant-numeric:tabular-nums}.bar{height:7px;background:#eceef2;"
           "border-radius:4px;overflow:hidden;margin-bottom:3px}"
           ".bar>i{display:block;height:100%;background:linear-gradient(90deg,#4c7cf3,#8fb0ff)}"
           ".note{color:#666;font-size:13px;line-height:1.7}"
           ".tag{display:inline-block;background:#eef2ff;color:#3355cc;border-radius:4px;"
           "padding:1px 6px;font-size:12px;margin-left:6px}")
    parts = ["<!doctype html><meta charset='utf-8'><title>基准式评测实跑报告</title>",
             "<style>%s</style>" % css,
             "<h1>基准式评测实跑报告</h1><p class='note'>%s ｜ alang %s ｜ %d 次组合<br>"
             "口径借自 BFCL / GAIA / HotpotQA / TruthfulQA / IFEval / τ-bench，题目为本地新写</p>"
             % (root.name, ver, len(rows))]
    parts.append("<h2>判别力总览</h2><table><tr><th>套件</th><th>断言档位</th><th>封顶</th>"
                 "<th>该好的最低</th><th>该差的最高</th><th>分离度</th></tr>")
    for sid in ORDER:
        items = by.get(sid)
        if not items:
            continue
        good, bad = PAIRS[sid]
        gm = [r["pass_rate"] for r in items if r["agent_id"] in good]
        bm = [r["pass_rate"] for r in items if r["agent_id"] in bad]
        if gm and bm:
            g, b = min(gm) * 100, max(bm) * 100
            cells = ("<td class='num'>%.0f%%</td><td class='num'>%.0f%%</td>"
                     "<td class='num'><b>%+.0f pt</b></td>" % (g, b, g - b))
        else:
            lo = min(r["pass_rate"] for r in items) * 100
            hi = max(r["pass_rate"] for r in items) * 100
            cells = ("<td class='num'>—</td><td class='num'>—</td>"
                     "<td class='num'>不设对照（%.0f–%.0f%%）</td>" % (lo, hi))
        parts.append("<tr><td>%s <span class='tag'>%s</span></td><td>%s</td><td>%d</td>%s</tr>"
                     % (TAG[sid], sid, items[0]["tier"], items[0]["cap"], cells))
    parts.append("</table>")
    for sid in ORDER:
        items = by.get(sid)
        if not items:
            continue
        items.sort(key=lambda r: (-r["pass_rate"], r["p95_ms"]))
        parts.append("<h2>%s <span class='tag'>%s</span></h2><table><tr><th>#</th><th>智能体</th>"
                     "<th>家族</th><th>通过率</th><th>95%%CI</th><th>错误率</th><th>P95</th>"
                     "<th>未过</th></tr>" % (TAG[sid], sid))
        for i, r in enumerate(items, 1):
            pct = r["pass_rate"] * 100
            parts.append("<tr><td class='num'>%d</td><td>%s</td><td>%s</td><td class='num'>"
                         "<div class='bar'><i style='width:%.0f%%'></i></div>%.0f%%</td>"
                         "<td class='num'>%.0f–%.0f%%</td><td class='num'>%.0f%%</td>"
                         "<td class='num'>%.0f ms</td><td>%s</td></tr>"
                         % (i, r["agent"], r["family"], pct, pct, r["ci_low"] * 100,
                            r["ci_high"] * 100, r["error_rate"] * 100, r["p95_ms"],
                            "、".join(r["failed_ids"][:3]) or "—"))
        parts.append("</table>")
    (root / "report.html").write_text("".join(parts), encoding="utf-8")
    print("重建完成：%d 行 → %s" % (len(rows), root))


if __name__ == "__main__":
    main()
