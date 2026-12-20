"""smoke_v46：版本谱系审计 Lineage（同一套题纵向重跑 / 配对检验 / 隐性回退）。

不调真实模型：构造确定性的 attempt 数据，检查：
1. 6 题全修好 → trend=improved 且 McNemar p<0.05；
2. 通过率封顶、最新版个别题反复调工具且成本涨 >10% → 识别为 flat_ceiling_cost_regression，成本门禁红；
3. 输入里自报 passed=True 但回答不满足 expect → 必须按套件重判为失败（不信任自报）；
4. 题级回退 → gate 红并点名回退题；
5. 报告先有人话结论，且带边界声明。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from alang.lineage import lineage_audit, lineage_markdown  # noqa: E402

FAILS: list[str] = []
TOTAL = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global TOTAL
    TOTAL += 1
    print(("✅" if ok else "❌") + " " + name + (("  ← " + detail) if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


def suite(n: int = 6):
    return {"schema": "suite/1", "id": "synthetic_lineage", "cases": [
        {"id": "Q%d" % (i + 1), "input": "q%d" % i, "expect": {"contains": "ok"}} for i in range(n)
    ]}


def att(cid: str, text: str, *, cost: float = 0.001, tools: int = 1, repeat: int = 1,
        passed: bool | None = None) -> dict:
    d = {"case_id": cid, "repeat": repeat, "text": text, "error": None,
         "tool_calls": [{"name": "t", "arguments": {"i": k}} for k in range(tools)],
         "cost_cny": cost, "input_tokens": 100, "output_tokens": 10, "latency_ms": 100.0,
         "api_calls": tools + 1}
    if passed is not None:
        d["passed"] = passed
    return d


def manifest(v1: list[dict], v2: list[dict], **kw) -> dict:
    return {"schema": "alang-lineage/1.0", "agent": "demo", "model": "mock",
            "suite": suite(), "versions": [
                {"label": "v1", "attempts": v1}, {"label": "v2", "attempts": v2}]}


# 1) 6 题全修好
v1 = [att("Q%d" % i, "bad") for i in range(1, 7)]
v2 = [att("Q%d" % i, "ok") for i in range(1, 7)]
rep = lineage_audit(manifest(v1, v2))
check("全修好 → improved", rep["trend"] == "improved", str(rep["trend"]))
check("McNemar 精确 p=0.03125", abs(rep["comparisons"][0]["mcnemar_exact_p"] - 0.03125) < 1e-9,
      str(rep["comparisons"][0]["mcnemar_exact_p"]))
check("修好题列出 6 道", len(rep["summary"]["questions_fixed_first_to_last"]) == 6)
check("无回退时 gate 通过", rep["summary"]["gate_ok"] is True)

# 2) 天花板 + 隐性成本退化
v1 = [att("Q%d" % i, "ok", cost=0.001, tools=1) for i in range(1, 7)]
v2 = [att("Q%d" % i, "ok", cost=0.0012, tools=(6 if i == 3 else 1)) for i in range(1, 7)]
rep = lineage_audit(manifest(v1, v2), max_cost_increase_pct=10.0)
check("天花板 + 反复调工具 → flat_ceiling_cost_regression",
      rep["trend"] == "flat_ceiling_cost_regression", str(rep["trend"]))
overhead = rep["summary"]["efficiency"].get("tool_call_overhead_questions") or []
check("点名隐性退化题 Q3", [x["id"] for x in overhead] == ["Q3"], str(overhead))
check("成本门禁变红", rep["summary"]["gate_ok"] is False and any("成本" in x for x in rep["summary"]["gate_reasons"]),
      str(rep["summary"]["gate_reasons"]))

# 3) 不信自报 passed=True
v1 = [att("Q%d" % i, "bad", passed=True) for i in range(1, 7)]
v2 = [att("Q%d" % i, "ok", passed=True) for i in range(1, 7)]
rep = lineage_audit(manifest(v1, v2))
check("自报 passed=True 但答错 → 按套件重判为 0 通过", rep["versions"][0]["pass_rate"] == 0.0,
      str(rep["versions"][0]["pass_rate"]))

# 4) 题级回退
v1 = [att("Q%d" % i, "ok") for i in range(1, 7)]
v2 = [att("Q%d" % i, "bad" if i == 2 else "ok") for i in range(1, 7)]
rep = lineage_audit(manifest(v1, v2))
check("回退题被点名 Q2", rep["summary"]["questions_broken_first_to_last"] == ["Q2"],
      str(rep["summary"]["questions_broken_first_to_last"]))
check("题级回退 → gate 红", rep["summary"]["gate_ok"] is False, str(rep["summary"]["gate_reasons"]))

# 5) Markdown 人话与边界
md = lineage_markdown(rep)
check("Markdown 含『一句话结论』", "一句话结论" in md)
check("Markdown 含边界声明", "边界" in md and "不代表上游没改进" in md)

print("\n%d PASS / %d FAIL" % (TOTAL - len(FAILS), len(FAILS)))
if FAILS:
    print("FAILS:", "；".join(FAILS))
    raise SystemExit(1)
