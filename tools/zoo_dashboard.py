"""从真实跑分产物生成动物园数据分析看板（HTML，图表全部由实测数据驱动）。

    python tools/zoo_dashboard.py

读取：alang-agent-zoo/reports/zoo/*.json、quality 前后报告、pipeline 压测报告。
输出：reports/v0.18.4/zoo-dashboard.html
不写死任何分数；所有数字来自文件。
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ZOO = ROOT / "alang-agent-zoo" / "reports" / "zoo"
OUT = ROOT / "reports" / "v0.18.4" / "zoo-dashboard.html"

SETS = ["qa_grounded", "qa_content", "qa_citation", "tool_flow",
        "tool_args", "abstain", "structure", "perf"]
FOCUS = ["假引用", "检索增强", "严谨拒答", "编造型", "复读机",
         "工具型", "工具参数错", "慢但正确", "必崩"]


def load_sets() -> dict:
    out = {}
    for name in SETS:
        d = json.loads((ZOO / (name + ".json")).read_text(encoding="utf-8"))
        a = d["assertions"]
        board = []
        for r in d["rows"]:
            board.append({
                "name": r["name"], "rank": r["rank"], "score": r["score"],
                "pass": r["pass_rate"], "p95": r["p95_ms"],
                "error": r["error_rate"], "asserted": r["asserted"],
            })
        out[name] = {
            "tier": a["tier"], "cap": a["cap"], "quality": a["quality_claimed"],
            "checks": a["checks"], "winner": board[0]["name"] if board else "-",
            "started": d["started_at"], "rows": board,
        }
    return out


def load_quality() -> dict:
    before = json.loads((ROOT / "reports/quality/quality.json").read_text(encoding="utf-8"))
    after = json.loads((ROOT / "reports/v0.18.4/quality-current.json").read_text(encoding="utf-8"))
    return {"before": {"score": before["score"], "grade": before["grade"],
                       "warning": before["counts"]["warning"],
                       "error": before["counts"]["error"],
                       "lines": before["totals"]["lines"]},
            "after": {"score": after["score"], "grade": after["grade"],
                      "warning": after["counts"]["warning"],
                      "error": after["counts"]["error"],
                      "lines": after["totals"]["lines"]}}


def load_pipeline() -> dict:
    p = ROOT / "reports/pipeline/pipeline-500qps-1640.json/pipeline-20261204-124032.json"
    d = json.loads(p.read_text(encoding="utf-8"))
    return {"meta": d["meta"], "overall": d["overall_score"],
            "duration": d["duration_s"], "verdict": d["verdict"],
            "stages": [{"name": s["name"], "score": s["score"],
                        "ms": s.get("duration_ms", 0)} for s in d["stages"]]}


def load_evalcards() -> dict:
    """从 AER 评测单读改进意见分布；文件不存在时返回空，不让看板崩。"""
    cards = ZOO / "evalcards"
    out: dict = {}
    for name in SETS:
        p = cards / (name + ".aer.json")
        if not p.is_file():
            continue
        d = json.loads(p.read_text(encoding="utf-8"))
        prio = {"P0": 0, "P1": 0, "P2": 0}
        for item in d.get("improvements", []):
            key = item.get("priority", "P2")
            if key in prio:
                prio[key] += 1
        out[name] = {"tier": d["evaluation"]["assertion_tier"],
                     "improvements": len(d.get("improvements", [])),
                     "prio": prio,
                     "contract_q": len(d.get("contract", {}).get("questions", []))}
    return out


def build_data() -> dict:
    sets = load_sets()
    return {
        "sets": sets,
        "quality": load_quality(),
        "pipeline": load_pipeline(),
        "evalcards": load_evalcards(),
        "focus": FOCUS,
    }


def main() -> None:
    data = build_data()
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    html = HTML.replace("__DATA__", payload)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(html, encoding="utf-8")
    print("看板已生成：%s（%d 字节）" % (OUT, OUT.stat().st_size))


HTML = (Path(__file__).resolve().parent / "zoo_dashboard.html").read_text(encoding="utf-8")


if __name__ == "__main__":
    main()
