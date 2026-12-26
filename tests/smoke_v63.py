"""smoke_v63 —— diff 识别同名用例定义变化，不把定义改动误报为回归/修复。

背景：agno #12676 中，两次 SearchEval 的 expected target 变了、query 不变，
compare 仍把结果计入 paired delta，报出 -0.5 的假回归。A-Lang 的 diff 通常靠
suite_fingerprint 拦不同题，但老结果可能没有指纹或指纹过期；因此在逐用例层
再比较 input / 断言期望，定义变了的用例标记 changed，不参与 fixed/broken/
still_failed 与通过率判定。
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
    # 故意复用同一 suite_fingerprint，模拟旧结果缺指纹或指纹未更新的场景
    return {
        "meta": {"run_id": run_id, "suite_id": "diff_changed_smoke",
                 "suite_version": "1.0", "suite_fingerprint": "fp-same"},
        "metrics": {"pass_rate": pass_rate,
                    "pass_rate_ci": {"n": len(cases), "low": 0.2, "high": 0.9}},
        "cases": cases,
    }


def check(name: str, expected, passed: bool) -> dict:
    return {"name": name, "passed": passed, "expected": expected, "actual": expected}


def main() -> int:
    base = mk_result("base", [
        # 同名用例，断言期望从 x 改成 y，同时结果由 fail→pass
        {"id": "EXPECT_CHANGED", "input": "q", "passed": False,
         "checks": [check("text", "x", False)]},
        # 输入改了，结果由 pass→fail
        {"id": "INPUT_CHANGED", "input": "q1", "passed": True,
         "checks": [check("text", "x", True)]},
        # 输入改了，仍然 fail
        {"id": "FAIL_BOTH_CHANGED", "input": "q-old", "passed": False,
         "checks": [check("text", "x", False)]},
        # 真实的定义不变、pass→fail 回归
        {"id": "REGRESSION", "input": "q-reg", "passed": True,
         "checks": [check("text", "ok", True)]},
        # 对照：定义不变、都通过
        {"id": "CONTROL", "input": "q-ctrl", "passed": True,
         "checks": [check("text", "ok", True)]},
        # 老结果缺 checks：只看 input（相同），不误判为定义变化
        {"id": "OLD_NO_CHECKS", "input": "q-old-shape", "passed": False},
    ], 0.5)
    cand = mk_result("cand", [
        {"id": "EXPECT_CHANGED", "input": "q", "passed": True,
         "checks": [check("text", "y", True)]},
        {"id": "INPUT_CHANGED", "input": "q2", "passed": False,
         "checks": [check("text", "x", False)]},
        {"id": "FAIL_BOTH_CHANGED", "input": "q-new", "passed": False,
         "checks": [check("text", "x", False)]},
        {"id": "REGRESSION", "input": "q-reg", "passed": False,
         "checks": [check("text", "ok", False)]},
        {"id": "CONTROL", "input": "q-ctrl", "passed": True,
         "checks": [check("text", "ok", True)]},
        {"id": "OLD_NO_CHECKS", "input": "q-old-shape", "passed": False,
         "checks": [check("status_ok", "old-new", False)]},
    ], 0.25)

    rep = diff_runs(base, cand)
    ok("同名但 input/期望变化的用例标记为 changed",
       rep.changed == ["EXPECT_CHANGED", "INPUT_CHANGED", "FAIL_BOTH_CHANGED"],
       str(rep.changed))
    ok("定义变化的用例不进入 fixed/broken/still_failed",
       rep.fixed == [] and rep.broken == ["REGRESSION"]
       and rep.still_failed == ["OLD_NO_CHECKS"],
       str((rep.fixed, rep.broken, rep.still_failed)))
    ok("定义变化的用例不污染 still_passed",
       rep.still_passed == 1, str(rep.still_passed))
    ok("真实回归仍被判为 regressed",
       rep.regressed is True and rep.broken == ["REGRESSION"])
    md = rep.to_markdown()
    ok("Markdown 展示用例定义变化且不计入回归结论",
       "## 用例定义变化（不参与回归判定）" in md
       and "`EXPECT_CHANGED`" in md
       and "定义变化 3" in md, md)
    ok("to_dict 可 JSON 序列化并包含 changed",
       rep.to_dict().get("changed") == rep.changed
       and bool(json.dumps(rep.to_dict(), ensure_ascii=False)))
    ok("配对通过率只算定义一致的同题",
       abs(rep.paired_base_pass_rate - 2 / 3) < 1e-9
       and abs(rep.paired_cand_pass_rate - 1 / 3) < 1e-9
       and abs(rep.paired_pass_rate_delta + 1 / 3) < 1e-9
       and "配对通过率" in md, md)

    # 只有定义变化、没有真实回归时，verdict 也明确说明变化条数。
    only_changed = diff_runs(
        mk_result("b2", [{"id": "X", "input": "a", "passed": True,
                          "checks": [check("text", "1", True)]}], 1.0),
        mk_result("c2", [{"id": "X", "input": "b", "passed": False,
                          "checks": [check("text", "1", False)]}], 0.0),
    )
    ok("仅定义变化时不判回归且 verdict 说明未计入",
       only_changed.regressed is False and only_changed.changed == ["X"]
       and only_changed.paired_pass_rate_delta is None
       and "用例定义变化未计入配对" in only_changed.to_markdown(),
       only_changed.to_markdown())

    # 定义完全一致时不出现 changed 段落噪声。
    clean = diff_runs(
        mk_result("b3", [{"id": "Y", "input": "a", "passed": True,
                          "checks": [check("text", "1", True)]}], 1.0),
        mk_result("c3", [{"id": "Y", "input": "a", "passed": True,
                          "checks": [check("text", "1", True)]}], 1.0),
    )
    ok("定义一致时不输出定义变化段落",
       clean.changed == [] and "用例定义变化" not in clean.to_markdown())

    print(f"smoke_v63: {PASS} checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())