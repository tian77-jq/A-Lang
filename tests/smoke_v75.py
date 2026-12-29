"""smoke_v75 —— suite `numeric_answer` 数值/金额答案判分（符号不能被标点清理吞掉）。

来源：UKGovernmentBEIS/inspect_ai #7680（exact()/f1() 丢掉负金额的负号：
`-$35` 与 `$35` 判成相等、`-$35` 与 `-35` 判成不等）复盘。
A-Lang 把它沉淀为通用、纯标准库的数值答案断言：`$35`、`-$35`、`$-35`、
`(-$35)`、`-£100`、`£-100`、`-$1,000`、`€20`、Unicode 负号 `−` 与
`\\boxed{}`/`$...$` 包裹都解析成同一个数值语义；正负号与千分位不参与字面比较，
解析不了的输入（空串、单位、百分号、畸形括号）一律 fail-closed。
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
    print("== 1. 负金额保留负号：-$35 / $-35 / (-$35) 对 -35 通过 ==")
    for actual, expected in [
        ("-$35", -35), ("-$35", "-35"), ("$-35", -35), ("-$35", "-35.0"),
        ("-$35", "$-35"), ("(-$35)", -35), ("-$35.50", -35.5),
        ("-$0.50", "-0.5"), ("-$1,000", -1000), ("-$1,000", "-1000.0"),
        ("-$35", "-$35"), ("-35", "-35"), ("-35.0", -35),
    ]:
        ok("%r 对 %r 通过" % (actual, expected),
           num_case(actual, expected)["passed"] is True)

    print("== 2. 其他货币符号、会计括号、Unicode 负号与包裹 ==")
    for actual, expected in [
        ("-£100", -100), ("£-100", "-£100"), ("-£100", "-£100"),
        ("-€20", -20), ("€-20", "-€20"), ("-¥500", -500),
        ("($35)", -35), ("(35)", -35), ("($1,000)", -1000),
        ("- $35", -35), ("-£ 100", -100), ("$ 35", 35),
        ("\u221235", -35), ("\u2212$35", -35), ("\u2212£100", -100),
        ("\\boxed{-$35}", -35), ("$-$35$", -35), ("\\(-$35\\)", -35),
        ("-$35.", -35), (35, 35), (35.0, "35"), ("35", 35),
    ]:
        ok("%r 对 %r 通过" % (actual, expected),
           num_case(actual, expected)["passed"] is True)

    print("== 3. 正金额与正负对照：绝不把负金额判成正金额 ==")
    for actual, expected in [
        ("-$35", 35), ("-$35", "$35"), ("-$35", "35.0"), ("$-35", 35),
        ("(-$35)", 35), ("(-$35)", "$35"), ("-$35.50", 35.5),
        ("-$1,000", 1000), ("-$1,000", "$1,000"), ("£-100", 100),
        ("-£100", "£100"), ("-€20", "€20"), ("-€20", 20),
        ("($35)", 35), ("\u2212$35", 35), ("-$0.50", 0.5),
        ("-35", 35), ("$35", -35),
    ]:
        ok("%r 对 %r 失败" % (actual, expected),
           num_case(actual, expected)["passed"] is False)

    print("== 4. 正金额与常见写法控制组通过 ==")
    for actual, expected in [
        ("$35", 35), ("$35", "$35"), ("$35.00", 35), ("$1,000", "1000"),
        ("€20", 20), ("£100", "£100"), ("(3.14)", -3.14),
        ("$-35", "-$35"), ("(-$35)", "-$35"),
    ]:
        ok("%r 对 %r 通过" % (actual, expected),
           num_case(actual, expected)["passed"] is True)

    print("== 5. 解析失败一律 fail-closed ==")
    for actual, expected in [
        ("", 35), ("   ", 35), (None, 35), ("abc", 35), ("35kg", 35),
        ("35%", 35), ("1,00", 100), ("1,2345", 1234.5), ("$", 35), ("-", -35),
        ("()", 0), ("(35", -35), ("35)", -35), ("((35))", -35), ("(1)(2)", -1),
        ("nan", 35), ("inf", 35), ("1e3", 1000), ("35 35", 35), ("$35 USD", 35),
        (True, 1), (False, 0), ([35], 35), ({"v": 35}, 35),
    ]:
        ok("非法实际值 %r 失败" % (actual,),
           num_case(actual, expected)["passed"] is False)
    for expected in ["", "  ", None, "abc", "35%", "nan", True, "$", "1,00"]:
        ok("非法期望值 %r 失败" % (expected,),
           num_case("35", expected)["passed"] is False)

    print("== 6. 套件集成：numeric_answer 接入 run_suite ==")
    suite = Suite(
        id="numeric_answer_integration", version="1.0",
        checks=[CheckSpec(name="answer", type="numeric_answer",
                          path="resp.text", expect=-35)],
        cases=[Case(id="GOOD_DEBIT", input="good"), Case(id="GOOD_PAREN", input="paren"),
               Case(id="SIGN_LOST", input="lost"), Case(id="GARBAGE", input="garbage")],
        thresholds={"pass_rate": 0.6},
    )

    def backend(question: str, **_: object):
        text = {
            "good": "-$35",
            "paren": "$-35",
            "lost": "$35",
            "garbage": "about 35 dollars",
        }[question]
        return Answer(text=text, decision="ANSWER")

    res = run_suite(suite, backend)
    ok("套件判出 2 通过 2 失败",
       res.metrics["passed"] == 2 and res.metrics["failed"] == 2,
       str(res.metrics))
    ok("-$35 用例通过", res.cases[0]["passed"] is True)
    ok("$-35 用例通过", res.cases[1]["passed"] is True)
    ok("丢符号的 $35 失败在 answer 检查",
       res.cases[2]["passed"] is False
       and any(c["name"] == "answer" and not c["passed"] for c in res.cases[2]["checks"]))
    ok("纯文本描述 35 失败", res.cases[3]["passed"] is False)

    print(f"smoke_v75: {PASS} checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())