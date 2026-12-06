"""用衡鉴真实 MCP 工具跑 A-Lang 评测，并生成 AER 评测单。

复跑：
    cd D:/A-Lang
    python integrations/hengjian/run_eval.py

产物：
    reports/hengjian/<suite>.json        榜单（含真实逐题结果）
    reports/hengjian/<suite>.aer.json    AER 评测单（机读）
    reports/hengjian/<suite>.aer.md      AER 评测单（人读）
    reports/hengjian/summary.json        三套口径汇总
"""

from __future__ import annotations

import json
import statistics
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT))

from alang.agent import verify_answer
from alang.assertions import classify
from alang.leaderboard import _score

from adapter import HengjianAdapter

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
OUT = ROOT / "reports" / "hengjian"


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _merge_expect(expects: list[dict[str, Any]]) -> dict[str, Any]:
    """合并逐题断言为套件级断言，仅用于分档与契约展示。"""
    out: dict[str, Any] = {}
    for e in expects:
        for k, v in e.items():
            out.setdefault(k, v)
    return out


def _run_suite(adapter: HengjianAdapter, suite_name: str,
               indices: list[int]) -> dict[str, Any]:
    all_cases = adapter.cases["cases"]
    cases = [all_cases[i] for i in indices]
    questions = [c["question"] for c in cases]
    merged = _merge_expect([c["expect"] for c in cases])
    cov = classify(merged).to_dict()

    started = _now()
    rows_detail: list[dict[str, Any]] = []
    latencies: list[float] = []
    passed = 0
    errors = 0
    for case in cases:
        ans = adapter(case["question"])
        verdict = verify_answer(ans, case["expect"])
        ok = bool(verdict["passed"])
        passed += int(ok)
        errors += int(ans.error is not None)
        latencies.append(ans.latency_ms)
        rows_detail.append({
            "question": case["question"], "tool": case["tool"],
            "expected": case["expect"], "passed": ok,
            "failed_checks": [c["name"] for c in verdict["checks"] if not c["passed"]],
            "evidence_ids": list(ans.citations),
        })

    total = len(cases)
    pass_rate = passed / total
    error_rate = errors / total
    # 单产品无跨 agent 归一化基准，延迟分固定 1.0；不拿绝对延迟冒充性能结论。
    score = round(min(_score(pass_rate, 1.0, error_rate, True), cov["cap"]), 2)
    p95 = sorted(latencies)[max(0, min(total - 1, int(0.95 * total) - 1))]

    row = {
        "rank": 1, "name": adapter.name, "version": adapter.version,
        "capabilities": ["verify_filing", "trace_fact", "preview_report"],
        "score": score, "score_raw": round(_score(pass_rate, 1.0, error_rate, True), 2),
        "score_cap": cov["cap"], "assertion_tier": cov["tier"],
        "quality_claimed": cov["quality_claimed"],
        "pass_rate": round(pass_rate, 4), "error_rate": round(error_rate, 4),
        "actual_qps": 0.0, "mean_ms": round(statistics.mean(latencies), 3),
        "p50_ms": round(statistics.median(latencies), 3), "p95_ms": round(p95, 3),
        "total": total, "passed": passed, "errors": errors,
        "total_tokens": 0, "cost": 0.0, "asserted": True,
        "notes": ["延迟分固定 1.0：单产品评测无跨 agent 归一化基准",
                  "被测对象为衡鉴 MCP 只读核验工具层，非端到端生成链"],
    }
    board = {
        "protocol": "alp/1", "questions": questions, "qps": 0.0,
        "duration": None, "concurrency": 1, "warmup": 0,
        "expect": merged, "assertions": cov,
        "started_at": started, "finished_at": _now(),
        "scoring": "100*(0.5*pass_rate + 0.3*latency + 0.2)*(1-error_rate)^2；"
                   "延迟分固定 1.0；断言强度=%s，得分封顶 %.0f" % (cov["tier"], cov["cap"]),
        "rows": [row],
    }
    board["detail"] = rows_detail  # 逐题证据，AER 生成时不消费
    return {"name": suite_name, "board": board, "row": row, "detail": rows_detail}


def _save_evalcard(board_path: Path, aer_path: Path) -> None:
    from alang.eval_record import from_dict

    subprocess.run(
        [sys.executable, "-m", "alang", "evalcard", "make",
         "--input", str(board_path), "--out", str(aer_path)],
        cwd=str(ROOT), check=True, capture_output=True, text=True,
    )
    # CLI 生成的是通用复跑占位符；换成这条 PoC 真实可执行的命令。
    rec = from_dict(json.loads(aer_path.read_text(encoding="utf-8")))
    rec.reproduction = {
        "command": "cd D:/A-Lang && python integrations/hengjian/run_eval.py",
        "note": "复用 integrations/hengjian/cases.json 的题集与断言；被测数据在 "
                "D:/Financial Agent/dev/finrisk/mcp_public/workbench.db，换快照需重新提取真实 ID",
    }
    rec.save(aer_path)


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    adapter = HengjianAdapter()
    summary: list[dict[str, Any]] = []
    for suite_name, spec in adapter.cases["suites"].items():
        result = _run_suite(adapter, suite_name, spec["cases"])
        board = result["board"]
        detail = board.pop("detail")
        board_path = OUT / ("%s.json" % suite_name)
        board_path.write_text(json.dumps(board, ensure_ascii=False, indent=2) + "\n",
                              encoding="utf-8")
        aer_path = OUT / ("%s.aer.json" % suite_name)
        _save_evalcard(board_path, aer_path)
        row = result["row"]
        summary.append({
            "suite": suite_name, "tier": row["assertion_tier"],
            "cap": row["score_cap"], "quality_claimed": row["quality_claimed"],
            "score": row["score"], "pass_rate": row["pass_rate"],
            "passed": row["passed"], "total": row["total"],
            "improvements": len(json.loads(aer_path.read_text(encoding="utf-8"))["improvements"]),
        })
        print("[%s] tier=%s cap=%.0f pass=%d/%d score=%.2f"
              % (suite_name, row["assertion_tier"], row["score_cap"],
                 row["passed"], row["total"], row["score"]))
        for d in detail:
            if not d["passed"]:
                print("   FAIL %s -> %s" % (d["question"], ",".join(d["failed_checks"])))

    (OUT / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("AER evalcards:", len(list(OUT.glob("*.aer.json"))))
    control_probe()
    return 0


def control_probe() -> None:
    """口径分辨力对照：伪造 ID 的替身必须被 citation_exists 抓住。

    对照组不是真产品，只用于证明「换断言能分辨行为」；结果单独落盘，不混入衡鉴评测单。
    """
    from alang import Answer
    from alang.agent import verify_answer as va

    cases = json.loads((HERE / "cases.json").read_text(encoding="utf-8"))["cases"]
    strict = [cases[i] for i in (8, 9, 10, 11)]

    def fake(_q: str) -> Answer:
        # 文本里有 unit_code，引用长得像 EV-xxx，但全是伪造 ID。
        return Answer(text='{"unit_code":"CNY_MM","evidence_id":"EV-fake-0001"}',
                      decision="ANSWER", citations=["EV-fake-0001"])

    out: list[dict[str, Any]] = []
    for c in strict:
        v = va(fake(c["question"]), c["expect"])
        failed = [x["name"] for x in v["checks"] if not x["passed"]]
        passed = [x["name"] for x in v["checks"] if x["passed"]]
        out.append({"question": c["question"], "overall_passed": v["passed"],
                    "passed_checks": passed, "failed_checks": failed})
    (OUT / "control-check.json").write_text(
        json.dumps({"note": "对照组：伪造引用替身，非真产品。证明 citation_contains 会被"
                            "形似 ID 骗过，citation_exists 用真实白名单拦住。",
                    "cases": out}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8")
    print("control probe: %d/%d rejected" %
          (sum(1 for x in out if not x["overall_passed"]), len(out)))


if __name__ == "__main__":
    raise SystemExit(main())
