"""smoke_v78 —— suite `numeric_answer` 认识印度式数字分组与 ₹。

来源：UKGovernmentBEIS/inspect_ai #7686（math() 对印度分组金额 `₹7,75,000`
对比 `775000` 判错，反而把 `₹7,75,000` 对 `75000` 判对）。A-Lang 的
`numeric_answer` 同样只认西式千分位 `1,234,567`，这里把它扩成「西式或印度式
分组同一语义」：末三位一组、往左每两位一组（`1,80,077.92` → 180077.92），
货币符号增加 `₹`；畸形分组（`12,34,56`、`123,45,678`）、未分组残留（`1,00`）
仍 fail-closed。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from alang.agent import Answer  # noqa: E402
from alang.suite import Case, CheckSpec, Suite, judge, run_suite  # noqa: E402

PASS = 0


def ok(name: str, cond: bool, detail: str = "") -> None:
    global PASS
    assert cond, "%s 失败 %s" % (name, detail)
    PASS += 1
    print("[OK] " + name)


def num_case(actual, expected):
    spec = CheckSpec(name="ans", type="numeric_answer", path="resp.text",
                     expect=expected)
    return judge(spec, {"resp": {"text": actual}})


def main() -> int:
    print("== 1. 印度分组金额与等值数值判对（issue 原表） ==")
    for actual, expected in [
        ("₹7,75,000", 775000), ("₹7,75,000", "775000"), ("₹82,50,000", 8250000),
        ("₹30,00,000", 3000000), ("7,75,000", "775000"),
        ("₹7,75,000", 775000.0), ("₹ 7,75,000", 775000),
    ]:
        ok("%r 对 %r 通过" % (actual, expected),
           num_case(actual, expected)["passed"] is True)

    print("== 2. 同根因变体：小数、长数字、负号与包裹 ==")
    for actual, expected in [
        ("1,80,077.92", 180077.92), ("₹7,75,000.50", 775000.5),
        ("45,67,890", 4567890), ("1,23,456", 123456), ("₹12,34,567", 1234567),
        ("-7,75,000", -775000), ("₹7,75,000", "7,75,000"),
        ("\\boxed{₹7,75,000}", 775000), ("$7,75,000", 775000),
        ("₹1,00,000", 100000), ("₹10,00,000", 1000000),
    ]:
        ok("%r 对 %r 通过" % (actual, expected),
           num_case(actual, expected)["passed"] is True)

    print("== 3. 错目标绝不误判 ==")
    for actual, expected in [
        ("₹7,75,000", 75000), ("₹7,75,000", 77500), ("₹7,75,000", 775001),
        ("₹82,50,000", 825000), ("1,80,077.92", 180077), ("-7,75,000", 775000),
    ]:
        ok("%r 对 %r 失败" % (actual, expected),
           num_case(actual, expected)["passed"] is False)

    print("== 4. 畸形分组与既有 fail-closed 控制组不变 ==")
    for actual, expected in [
        ("12,34,56", 123456), ("123,45,678", 12345678), ("1,00", 100),
        ("1,2345", 1234.5), ("7,75,00,0", 775000), ("7,,75,000", 775000),
        ("₹", 0), ("₹7,75,000 kg", 775000), ("7,75,000%", 775000),
    ]:
        ok("非法实际值 %r 失败" % (actual,),
           num_case(actual, expected)["passed"] is False)
    for expected in ["7,75,000 kg", "12,34,56", "₹"]:
        ok("非法期望值 %r 失败" % (expected,),
           num_case("775000", expected)["passed"] is False)

    print("== 5. 西式千分位与既有货币写法控制组通过 ==")
    for actual, expected in [
        ("$1,000", "1000"), ("1,234", 1234), ("12,345,678", 12345678),
        ("1,234.5", 1234.5), ("-$1,000", -1000), ("£100", "£100"),
        ("₹325,000", 325000), ("₹325,000", "325,000"),
    ]:
        ok("%r 对 %r 通过" % (actual, expected),
           num_case(actual, expected)["passed"] is True)

    print("== 6. 套件集成：numeric_answer 接入 run_suite ==")
    suite = Suite(
        id="numeric_answer_indian_grouping", version="1.0",
        checks=[CheckSpec(name="answer", type="numeric_answer",
                          path="resp.text", expect=775000)],
        cases=[Case(id="INDIAN_RUPEE", input="inr"),
               Case(id="PLAIN_INDIAN", input="plain"),
               Case(id="WRONG_TARGET", input="wrong"),
               Case(id="MALFORMED", input="bad")],
        thresholds={"pass_rate": 0.5},
    )

    def backend(question: str, **_: object):
        text = {
            "inr": "₹7,75,000",
            "plain": "7,75,000",
            "wrong": "75000",
            "bad": "12,34,56",
        }[question]
        return Answer(text=text, decision="ANSWER")

    res = run_suite(suite, backend)
    ok("套件判出 2 通过 2 失败",
       res.metrics["passed"] == 2 and res.metrics["failed"] == 2,
       str(res.metrics))
    ok("₹7,75,000 用例通过", res.cases[0]["passed"] is True)
    ok("7,75,000 用例通过", res.cases[1]["passed"] is True)
    ok("75000 用例失败", res.cases[2]["passed"] is False)
    ok("畸形分组 12,34,56 用例失败", res.cases[3]["passed"] is False)

    print(f"smoke_v78: {PASS} checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
