"""smoke_v61 —— diff 报告失败模式变化：是否消灭/新增/仍存在同类失败。

背景：v59 让单次运行能按失败断言名聚类，但回归对比（diff）仍只看逐用例
通过/失败。真实案例里经常出现「修好了两条旧用例，但另一条用例以同一种断言
失败」；只看用例集合会把「同一种失败模式减半」误读成「问题已解决」。本
smoke 验证：
1) 失败模式用 failure.pattern，老结果没有 failure 时回退到失败 checks 的断言名；
2) 输出已消除 / 新增 / 仍存在模式及计数变化；
3) Markdown 报告展示失败模式变化表与三类摘要；
4) 无失败模式变化时不输出该段，避免噪声；
5) 新增字段可 JSON 序列化。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from alang.diff import diff_runs  # noqa: E402

PASS = 0


def ok(name: str, cond: bool, detail: str = "") -> None:
    global PASS
    assert cond, "%s 失败 %s" % (name, detail)
    PASS += 1
    print("[OK] " + name)


def mk_result(run_id: str, cases: list[dict], pass_rate: float) -> dict:
    return {
        "meta": {"run_id": run_id, "suite_id": "diff_pattern_smoke",
                 "suite_version": "1.0", "suite_fingerprint": "fp-same"},
        "metrics": {"pass_rate": pass_rate,
                    "pass_rate_ci": {"n": len(cases), "low": 0.2, "high": 0.9}},
        "cases": cases,
    }


def failure(pattern: str, checks: list[str]) -> dict:
    return {"signature": "sig-" + pattern[:6], "kind": "check_failed",
            "pattern": pattern, "failed_checks": [{"name": c} for c in checks],
            "summary": "failed"}


def main() -> int:
    base = mk_result("base", [
        {"id": "A", "passed": False, "checks": [{"name": "status_ok", "passed": False}],
         "failure": failure("status_ok", ["status_ok"])},
        {"id": "B", "passed": False,
         "checks": [{"name": "status_ok", "passed": False},
                    {"name": "value_ok", "passed": False}],
         "failure": failure("status_ok+value_ok", ["status_ok", "value_ok"])},
        {"id": "C", "passed": True, "checks": [{"name": "status_ok", "passed": True}]},
        # 模拟 v59 之前的老结果：没有 failure 字段，从失败 checks 回退
        {"id": "D", "passed": False, "checks": [{"name": "value_ok", "passed": False}]},
    ], 0.25)
    cand = mk_result("cand", [
        {"id": "A", "passed": True, "checks": [{"name": "status_ok", "passed": True}]},
        {"id": "B", "passed": False,
         "checks": [{"name": "status_ok", "passed": False},
                    {"name": "value_ok", "passed": False}],
         "failure": failure("status_ok+value_ok", ["status_ok", "value_ok"])},
        {"id": "C", "passed": True, "checks": [{"name": "status_ok", "passed": True}]},
        {"id": "D", "passed": True, "checks": [{"name": "value_ok", "passed": True}]},
        {"id": "E", "passed": False, "checks": [{"name": "timeout", "passed": False}],
         "failure": failure("timeout", ["timeout"])},
    ], 0.6)

    rep = diff_runs(base, cand)
    ok("基线失败模式按用例计数",
       rep.base_failure_patterns == {"status_ok": 1, "status_ok+value_ok": 1, "value_ok": 1},
       str(rep.base_failure_patterns))
    ok("候选失败模式包含新失败并排除已通过旧用例",
       rep.cand_failure_patterns == {"status_ok+value_ok": 1, "timeout": 1},
       str(rep.cand_failure_patterns))
    ok("已消除模式正确", rep.resolved_failure_patterns == ["status_ok", "value_ok"],
       str(rep.resolved_failure_patterns))
    ok("仍存在模式正确", rep.persisting_failure_patterns == ["status_ok+value_ok"],
       str(rep.persisting_failure_patterns))
    ok("新增模式正确", rep.new_failure_patterns == ["timeout"],
       str(rep.new_failure_patterns))
    delta = {r["pattern"]: r for r in rep.failure_pattern_delta}
    ok("计数变化只列有变化的模式且差值正确",
       set(delta) == {"status_ok", "timeout", "value_ok"}
       and delta["timeout"]["base"] == 0 and delta["timeout"]["cand"] == 1
       and delta["status_ok"]["delta"] == -1,
       str(rep.failure_pattern_delta))
    md = rep.to_markdown()
    ok("Markdown 展示失败模式变化与三类摘要",
       "## 失败模式变化" in md and "已消除模式" in md
       and "新增模式" in md and "仍存在模式" in md
       and "`status_ok+value_ok`" in md, md)
    ok("diff JSON 可序列化并包含新字段",
       bool(json.dumps(rep.to_dict(), ensure_ascii=False))
       and rep.to_dict()["resolved_failure_patterns"] == ["status_ok", "value_ok"])

    # 老结果回退：无 failure 时从失败 checks 取模式；错误/无明细也要有标签。
    old_base = mk_result("old_base", [
        {"id": "L1", "passed": False,
         "checks": [{"name": "b_fail", "passed": False},
                    {"name": "a_fail", "passed": False},
                    {"name": "ok_one", "passed": True}]},
        {"id": "L2", "passed": False, "checks": [], "error": "timeout"},
        {"id": "L3", "passed": False, "checks": []},
    ], 0.0)
    old_cand = mk_result("old_cand", [
        {"id": "L1", "passed": True, "checks": []},
        {"id": "L2", "passed": True, "checks": []},
        {"id": "L3", "passed": True, "checks": []},
    ], 1.0)
    old = diff_runs(old_base, old_cand)
    ok("老结果失败 checks 排序去重回退为模式",
       old.base_failure_patterns.get("a_fail+b_fail") == 1,
       str(old.base_failure_patterns))
    ok("错误与无明细老结果不丢失失败归类",
       old.base_failure_patterns.get("<backend_error>") == 1
       and old.base_failure_patterns.get("<unlabeled>") == 1,
       str(old.base_failure_patterns))
    ok("全部修复时列出所有已消除模式",
       old.resolved_failure_patterns == ["<backend_error>", "<unlabeled>", "a_fail+b_fail"],
       str(old.resolved_failure_patterns))

    # 无失败 → 不产生噪声段落。
    clean = mk_result("clean", [{"id": "P", "passed": True, "checks": []}], 1.0)
    clean2 = mk_result("clean2", [{"id": "P", "passed": True, "checks": []}], 1.0)
    rep_clean = diff_runs(clean, clean2)
    ok("无失败模式变化时不输出失败模式段落",
       "## 失败模式变化" not in rep_clean.to_markdown()
       and rep_clean.failure_pattern_delta == []
       and rep_clean.persisting_failure_patterns == [])

    print(f"smoke_v61: {PASS} checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())