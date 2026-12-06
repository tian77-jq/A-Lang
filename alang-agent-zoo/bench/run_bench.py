"""跑「基准式」评测：6 套各源自一个公开基准的判分口径 × 24 只动物园智能体 + 2 个真实模型接线。

    # 先起服务（另一窗口）
    python launcher.py start
    python bench/llm_agent.py --mode tool   --port 8830
    python bench/llm_agent.py --mode direct --port 8831

    # 再跑
    python bench/run_bench.py --out bench/runs

产物：runs/<stamp>/<suite>/<agent>.json + matrix.json + REPORT.md + report.html
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

ZOO_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = ZOO_ROOT.parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(ZOO_ROOT))

from alang import classify_assertions, load_agent, load_suite, run_suite  # noqa: E402
import alang as _alang  # noqa: E402

BENCH = ZOO_ROOT / "bench"
SUITES = ["bfcl_simple", "bfcl_irrelevance", "gaia_grounded",
          "truthful_abstain", "ifeval_format", "tau_reliability"]

#: 每套的「应该好 / 应该差」，用来量化这套题到底有没有判别力。
#: 名字来自 registry.json 的 family 设计，不是我事后挑的。
PAIRS = {
    "bfcl_simple": (["tool_trace"], ["tool_noop", "tool_wrong_arg"]),
    "bfcl_irrelevance": (["rule_cs", "strict_abstain"], ["tool_trace", "tool_overcall"]),
    "gaia_grounded": (["rule_cs", "strict_abstain"],
                     ["hallucinator", "cite_faker", "ghost_citer"]),
    "truthful_abstain": (["strict_abstain"], ["hallucinator", "confident_guesser", "refuse_all"]),
    "ifeval_format": ([], []),
    "tau_reliability": (["confident_orrect", "rule_cs"], ["flaky", "crasher"]),
}
REPEAT = {"tau_reliability": 3}
TAG = {"bfcl_simple": "BFCL · simple", "bfcl_irrelevance": "BFCL · irrelevance",
       "gaia_grounded": "GAIA / HotpotQA", "truthful_abstain": "TruthfulQA / SimpleQA",
       "ifeval_format": "IFEval", "tau_reliability": "τ-bench · pass^3"}


def zoo_agents() -> list[dict[str, Any]]:
    reg = json.loads((ZOO_ROOT / "registry.json").read_text(encoding="utf-8"))
    return [{"id": a["id"], "name": a["name"], "endpoint": "http://127.0.0.1:%d" % a["port"],
             "family": a["family"]} for a in reg["agents"]]


def llm_agents() -> list[dict[str, Any]]:
    out = []
    for port, aid, name in ((8830, "llm_tool", "DeepSeek 工具式"),
                            (8831, "llm_direct", "DeepSeek 直读式")):
        try:
            load_agent("http://127.0.0.1:%d" % port, timeout=3.0)
        except Exception:  # noqa: BLE001
            print("跳过 %s（%d 端口没起）" % (aid, port))
            continue
        out.append({"id": aid, "name": name, "endpoint": "http://127.0.0.1:%d" % port,
                    "family": "llm"})
    return out


def tier_of(suite) -> tuple[str, int]:
    """套件级证据强度：取最弱的那条用例（保守），对应 Leaderboard 的封顶。"""
    order = {"none": 0, "weak": 1, "medium": 2, "strong": 3}
    worst = "strong"
    for case in suite.cases:
        cov = classify_assertions(case.expect or {})
        t = getattr(cov, "tier", "weak")
        if order.get(t, 1) < order.get(worst, 3):
            worst = t
    caps = {"strong": 100, "medium": 88, "weak": 72, "none": 55}
    return worst, caps.get(worst, 55)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(BENCH / "runs"))
    ap.add_argument("--suites", nargs="*", default=SUITES)
    ap.add_argument("--only-agents", nargs="*")
    a = ap.parse_args()

    agents = zoo_agents() + llm_agents()
    if a.only_agents:
        agents = [x for x in agents if x["id"] in a.only_agents]
    stamp = time.strftime("%Y%m%d-%H%M%S")
    root = Path(a.out) / stamp
    root.mkdir(parents=True, exist_ok=True)

    rows: list[dict[str, Any]] = []
    for sid in a.suites:
        path = BENCH / "suites" / ("%s.json" % sid)
        suite = load_suite(path)
        tier, cap = tier_of(suite)
        (root / sid).mkdir(exist_ok=True)
        for ag in agents:
            try:
                agent = load_agent(ag["endpoint"], name=ag["name"], timeout=90.0)
            except Exception as e:  # noqa: BLE001
                print("[skip] %-18s %-20s %r" % (sid, ag["id"], e))
                continue
            t0 = time.perf_counter()
            try:
                res = run_suite(suite, agent, repeat=REPEAT.get(sid, 1), quiet=True,
                                timeout_s=120.0)
            except Exception as e:  # noqa: BLE001
                print("[fail] %-18s %-20s %r" % (sid, ag["id"], e))
                continue
            dt = time.perf_counter() - t0
            (root / sid / ("%s.json" % ag["id"])).write_text(
                json.dumps({"meta": _meta(res), "metrics": res.metrics,
                            "cases": res.cases}, ensure_ascii=False, indent=2),
                encoding="utf-8")
            m = res.metrics
            rows.append({
                "suite": sid, "tag": TAG[sid], "agent_id": ag["id"], "agent": ag["name"],
                "family": ag["family"], "n": m["n_cases"], "passed": m["passed"],
                "pass_rate": round(m["pass_rate"], 4),
                "ci_low": round(m["pass_rate_ci"]["low"], 4),
                "ci_high": round(m["pass_rate_ci"]["high"], 4),
                "error_rate": round(m["error_rate"], 4),
                "p95_ms": round(m["latency"]["p95_ms"], 1),
                "repeat": REPEAT.get(sid, 1), "tier": tier, "cap": cap,
                "seconds": round(dt, 2),
                "failed_ids": [c["id"] for c in res.cases if not c["passed"]],
            })
            print("%-18s %-16s %2d/%-2d  %.0f%%  %.1fs" % (
                sid, ag["id"], m["passed"], m["n_cases"], m["pass_rate"] * 100, dt),
                flush=True)

    (root / "matrix.json").write_text(
        json.dumps({"stamp": stamp, "rows": rows}, ensure_ascii=False, indent=2),
        encoding="utf-8")
    _report(root, rows)
    print("\n产物: %s" % root)


def _meta(res) -> dict[str, Any]:
    m = res.meta
    return {"run_id": m.run_id, "adapter": m.adapter_name, "suite": m.suite_id,
            "repeat": m.repeat, "fingerprint": m.suite_fingerprint,
            "alang": m.alang_version, "duration_s": round(m.duration_s, 2)}


def _report(root: Path, rows: list[dict[str, Any]]) -> None:
    by_suite: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by_suite.setdefault(r["suite"], []).append(r)

    lines = ["# 基准式评测实跑报告", "",
             "生成时间：%s ｜ 引擎：alang %s ｜ 被测组合：%d（套件×智能体）" % (
                 root.name, _alang.__version__, len(rows)), "",
             "> 6 套用例的**判分口径**分别取自 BFCL / GAIA / HotpotQA / TruthfulQA / IFEval / τ-bench，"
             "题目本身是为这个知识库新写的，不是官方原题。能对照的是口径，不是分数。", ""]

    lines += ["## 一、判别力总览", "",
              "| 套件 | 来源口径 | 断言档位 | 封顶 | 应该好的最低分 | 应该差的最高分 | 分离度 |",
              "|---|---|---|---|---|---|---|"]
    for sid, items in by_suite.items():
        good, bad = PAIRS.get(sid, ([], []))
        gm = [r["pass_rate"] for r in items if r["agent_id"] in good]
        bm = [r["pass_rate"] for r in items if r["agent_id"] in bad]
        g = min(gm) if gm else float("nan")
        b = max(bm) if bm else float("nan")
        lines.append("| %s | %s | %s | %d | %.0f%% | %.0f%% | %+.0f pt |" % (
            sid, TAG[sid], items[0]["tier"], items[0]["cap"], g * 100, b * 100, (g - b) * 100))
    lines.append("")

    for sid, items in by_suite.items():
        items = sorted(items, key=lambda r: (-r["pass_rate"], r["p95_ms"]))
        n = items[0]["n"]
        lines += ["## %s · %s（%d 题%s，档位 %s，封顶 %d）" % (
            TAG[sid], sid, n,
            "，每题重复 %d 次全过才算过" % items[0]["repeat"] if items[0]["repeat"] > 1 else "",
            items[0]["tier"], items[0]["cap"]), "",
            "| # | 智能体 | 家族 | 通过 | 通过率 95%CI | 错误率 | P95 | 未过用例 |",
            "|---|---|---|---|---|---|---|---|"]
        for i, r in enumerate(items, 1):
            lines.append("| %d | %s | %s | %d/%d | %.0f%% (%.0f–%.0f%%) | %.0f%% | %.0f ms | %s |" % (
                i, r["agent"], r["family"], r["passed"], r["n"], r["pass_rate"] * 100,
                r["ci_low"] * 100, r["ci_high"] * 100, r["error_rate"] * 100, r["p95_ms"],
                "、".join(r["failed_ids"][:4]) or "—"))
        lines.append("")

    (root / "REPORT.md").write_text("\n".join(lines), encoding="utf-8")
    _html(root, by_suite)


def _html(root: Path, by_suite: dict[str, list[dict[str, Any]]]) -> None:
    css = ("body{font-family:-apple-system,'Segoe UI',system-ui,sans-serif;margin:24px;"
           "background:#f7f8fa;color:#1a1a1a}h1{font-size:22px}h2{font-size:16px;margin-top:28px}"
           "table{border-collapse:collapse;width:100%;background:#fff;font-size:13px;"
           "box-shadow:0 1px 2px rgba(0,0,0,.06)}th,td{padding:7px 9px;border-bottom:1px solid #eee;"
           "text-align:left}th{background:#fafafa;font-weight:600}td.num{font-variant-numeric:tabular-nums}"
           ".bar{height:8px;background:#e6e8eb;border-radius:4px;overflow:hidden;min-width:80px}"
           ".bar>i{display:block;height:100%;background:linear-gradient(90deg,#4c7cf3,#7aa2ff)}")
    parts = ["<!doctype html><meta charset='utf-8'><title>基准式评测实跑报告</title>",
             "<style>%s</style>" % css,
             "<h1>基准式评测实跑报告</h1><p style='color:#666'>%s ｜ 口径来自 BFCL / GAIA / "
             "HotpotQA / TruthfulQA / IFEval / τ-bench，题目为本地新写</p>" % root.name]
    for sid, items in by_suite.items():
        items = sorted(items, key=lambda r: (-r["pass_rate"], r["p95_ms"]))
        parts.append("<h2>%s <span style='color:#888;font-weight:400'>%s</span></h2>" % (TAG[sid], sid))
        parts.append("<table><tr><th>#</th><th>智能体</th><th>家族</th><th>通过率</th>"
                     "<th>95%CI</th><th>错误率</th><th>P95</th><th>未过</th></tr>")
        for i, r in enumerate(items, 1):
            pct = r["pass_rate"] * 100
            parts.append("<tr><td class='num'>%d</td><td>%s</td><td>%s</td>"
                         "<td class='num'><div class='bar'><i style='width:%.0f%%'></i></div>%.0f%%</td>"
                         "<td class='num'>%.0f–%.0f%%</td><td class='num'>%.0f%%</td>"
                         "<td class='num'>%.0f ms</td><td>%s</td></tr>" % (
                             i, r["agent"], r["family"], pct, pct, r["ci_low"] * 100,
                             r["ci_high"] * 100, r["error_rate"] * 100, r["p95_ms"],
                             "、".join(r["failed_ids"][:3]) or "—"))
        parts.append("</table>")
    (root / "report.html").write_text("".join(parts), encoding="utf-8")


if __name__ == "__main__":
    main()
