"""smoke_v70 —— 套件门槛必须是有限、非负且在合法范围内的数值。

对应上游复盘（crewAIInc/crewAI #11578）：optimize_image 在
`min_quality > initial_quality` 时跳过整个压缩循环，却仍把 PNG 字节改名为
.jpg，调用方拿到“成功”对象才发现格式错了。A-Lang 的同类风险是门槛配置：
NaN 与任何数做 `<` 比较都为 False，负数门槛对非负指标也永远达标，于是
全败套件会被静默判成 `thresholds_ok=True`。本测试锁定加载/校验/门禁三条
路径都必须 fail-closed，同时保留合法的比率与分组计数门槛。
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from alang import SuiteConfigError, suite  # noqa: E402
from alang.suite import Case, Suite, load_suite, run_suite, validate_suite  # noqa: E402

PASS = 0


def ok(name: str, cond: bool, detail: str = "") -> None:
    global PASS
    assert cond, "%s 失败 %s" % (name, detail)
    PASS += 1
    print("[OK] " + name)


def raises_config(fn) -> str | None:
    try:
        fn()
    except SuiteConfigError as exc:
        return str(exc)
    return None


def make_suite(thresholds: dict, tags: list[str] | None = None) -> Suite:
    return Suite(
        id="threshold_fail_closed",
        checks=[],
        cases=[
            Case(id="C1", input="q1", expect={"text": "yes"}, tags=tags or []),
            Case(id="C2", input="q2", expect={"text": "yes"}, tags=tags or []),
        ],
        thresholds=thresholds,
    )


def agent_mixed(question, turns=None):
    return {"text": "yes" if str(question) == "q1" else "no", "decision": "ANSWER"}


def agent_all_yes(question, turns=None):
    return {"text": "yes", "decision": "ANSWER"}


def main() -> int:
    print("== 1. 非法门槛在 validate_suite 阶段直接报错 ==")
    invalid_cases = [
        ("NaN", {"pass_rate": float("nan")}),
        ("Infinity", {"pass_rate": float("inf")}),
        ("-Infinity", {"pass_rate": float("-inf")}),
        ("负数", {"pass_rate": -0.1}),
        ("比率 > 1", {"pass_rate": 1.01}),
        ("分组比率 > 1", {"by_tag.security.pass_rate": 1.2}),
        ("error_rate > 1", {"error_rate": 1.1}),
        ("非数值字符串", {"pass_rate": "0.9"}),
        ("布尔值", {"pass_rate": True}),
    ]
    for label, thresholds in invalid_cases:
        msg = raises_config(lambda t=thresholds: validate_suite(make_suite(t)))
        ok("拒绝非法门槛：" + label, msg is not None, msg or "未抛错")

    print("== 2. meets_thresholds 直接调用也不能让坏门槛变绿灯 ==")
    msg_nan = raises_config(
        lambda: make_suite({"pass_rate": float("nan")}).meets_thresholds({"pass_rate": 0.0}))
    ok("NaN 门槛直接判定时抛 SuiteConfigError", msg_nan is not None, msg_nan or "")
    msg_neg = raises_config(
        lambda: make_suite({"pass_rate": -1}).meets_thresholds({"pass_rate": 0.0}))
    ok("负数门槛直接判定时抛 SuiteConfigError", msg_neg is not None, msg_neg or "")

    print("== 3. run_suite 在调用被测对象前就失败，不产生假达标 ==")
    called = {"n": 0}

    def spy_agent(question, turns=None):
        called["n"] += 1
        return {"text": "no"}

    msg_run = raises_config(
        lambda: run_suite(make_suite({"pass_rate": float("nan")}), spy_agent))
    ok("run_suite 对 NaN 门槛抛 SuiteConfigError", msg_run is not None, msg_run or "")
    ok("坏门槛不会先跑用例", called["n"] == 0, "calls=%d" % called["n"])

    print("== 4. suite.json 里的 NaN 门槛在加载期被拒绝 ==")
    raw = """{
      "schema": "suite/1",
      "id": "json_nan_threshold",
      "thresholds": {"pass_rate": NaN},
      "cases": [{"id": "C1", "input": "q", "expect": {"text": "yes"}}]
    }"""
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "suite.json"
        path.write_text(raw, encoding="utf-8")
        msg_load = raises_config(lambda: load_suite(path))
    ok("load_suite 拒绝含 NaN 门槛的 JSON", msg_load is not None, msg_load or "")

    print("== 5. 内联 SuiteBuilder 转对象后同样受保护 ==")
    with suite("inline_bad_threshold") as sb:
        sb.case("q", decision="ANSWER")
        sb.thresholds = {"pass_rate": float("nan")}
    msg_inline = raises_config(lambda: validate_suite(sb.to_suite()))
    ok("内联套件 NaN 门槛在 to_suite 校验时被拒绝", msg_inline is not None, msg_inline or "")

    print("== 6. 合法门槛与控制组保持原行为 ==")
    r_mid = run_suite(make_suite({"pass_rate": 0.5}), agent_mixed)
    ok("合法比率门槛 0.5：1/2 通过时达标",
       r_mid.metrics["thresholds_ok"] is True and r_mid.metrics["thresholds_failed"] == [],
       str(r_mid.metrics.get("thresholds_failed")))

    r_high = run_suite(make_suite({"pass_rate": 1.0}), agent_mixed)
    problems = " | ".join(r_high.metrics.get("thresholds_failed") or [])
    ok("合法比率门槛 1.0：1/2 通过时如实未达标",
       r_high.metrics["thresholds_ok"] is False and "低于门槛" in problems, problems)

    r_tag = run_suite(
        make_suite({
            "by_tag.security.pass_rate": 1.0,
            "by_tag.security.passed": 2,
            "by_tag.security.n": 2,
        }, tags=["security"]),
        agent_all_yes,
    )
    ok("分组计数门槛 >1 与 pass_rate=1.0 仍合法并通过",
       r_tag.metrics["thresholds_ok"] is True and r_tag.metrics["thresholds_failed"] == [],
       str(r_tag.metrics.get("thresholds_failed")))

    r_err = run_suite(make_suite({"error_rate": 0.0}), agent_all_yes)
    ok("error_rate=0.0 合法并通过", r_err.metrics["thresholds_ok"] is True)

    r_default = run_suite(make_suite({}), agent_mixed)
    ok("不写门槛时仍默认零容忍，1 条失败即未达标",
       r_default.metrics["thresholds_ok"] is False
       and any("默认零容忍" in x for x in r_default.metrics["thresholds_failed"]),
       str(r_default.metrics.get("thresholds_failed")))

    print(f"smoke_v70: {PASS} checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())