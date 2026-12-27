"""smoke_v67 —— suite `math_answer` 数学最终答案/等式链判分。

来源：UKGovernmentBEIS/inspect_ai #7641（math() 对等式链最终答案判错）复盘。
评测器/套件不能只做整串 equals：模型常把推导链写进最终答案框
（`\\boxed{\\dim V=2n^2+3n=n(2n+3).}`），需要按顶层 '=' 取最后一个值；
同时要拒绝 `x=2=3`、`1+1=2=5` 这类相邻数值常量可证矛盾的假等式链，
避免「只看最后一个值」把错误推导放过。纯标准库、不做符号代数猜测。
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


def math_case(actual, expected):
    spec = CheckSpec(name="ans", type="math_answer", path="resp.text",
                     expect=expected)
    return judge(spec, {"resp": {"text": actual}})


def main() -> int:
    print("== 1. math_answer 正例：等式链/赋值链取最后值 ==")
    issue = r"\boxed{\dim \mathcal{C}_2(\mathfrak{sp}_{2n})=2n^2+3n=n(2n+3).}"
    ok("issue 原答案框对最后形式通过", math_case(issue, "n(2n+3)")["passed"] is True)
    ok("boxed 含嵌套花括号通过",
       math_case(r"\boxed{\dim \mathcal{C}_2(\mathfrak{sp}_{2n})=n(2n+3)}",
                 "n(2n+3)")["passed"] is True)
    ok("LaTeX 等式链取最后形式通过",
       math_case(r"\boxed{\dim V=2n^2+3n=n(2n+3)}", "n(2n+3)")["passed"] is True)
    ok("纯数字链 1+1=2=4/2 对 2 通过", math_case("1+1=2=4/2", "2")["passed"] is True)
    ok("乘方链 2^2=4=8/2 对 4 通过", math_case("2^2=4=8/2", "4")["passed"] is True)
    ok("符号赋值链 a=b=c=3 对 3 通过", math_case("a=b=c=3", "3")["passed"] is True)
    ok("一致数值链 x=2=4/2 对 2 通过", math_case("x=2=4/2", "2")["passed"] is True)
    ok("LaTeX 分式 0.5 等价通过", math_case(r"x=0.5=\frac{1}{2}", "0.5")["passed"] is True)
    ok("数值格式差异 2.0 与 4/2 通过", math_case("2.0", "4/2")["passed"] is True)
    ok("$...$ 包裹/空白/尾句号通过",
       math_case(r"$ \boxed{ x = 2 = 4/2 } $", "2")["passed"] is True)
    ok("尾句号/空白规范化通过", math_case("n(2n+3).", "n(2n+3)")["passed"] is True)
    ok("表达式内空白规范化通过", math_case("2n^2 + 3n", "2n^2+3n")["passed"] is True)

    print("== 2. 单形式/单等式/无等号控制组 ==")
    ok("单形式 LaTeX 通过", math_case("2n^2+3n", "2n^2+3n")["passed"] is True)
    ok("单赋值 LaTeX 取右侧通过",
       math_case(r"\dim V=2n^2+3n", "2n^2+3n")["passed"] is True)
    ok("单等式链式控制组通过",
       math_case("2n^2+3n=n(2n+3)", "n(2n+3)")["passed"] is True)
    ok("单赋值 x=2 通过", math_case("x=2", "2")["passed"] is True)
    ok("无等号纯值 42 通过", math_case("42", "42")["passed"] is True)
    ok("比较运算符整串相等不误切", math_case("x<=2", "x<=2")["passed"] is True)

    print("== 3. 反例：错目标/矛盾链/畸形输入 fail-closed ==")
    ok("错目标失败", math_case(issue, "2n^2+3n")["passed"] is False)
    for chain, expected in [
        ("x=2=3", "3"), ("1=2=2", "2"), (r"\dim V=2=3", "3"),
        ("1+1=2=5", "5"), ("x=3=2", "2"), ("1=1=2", "2"),
    ]:
        ok("矛盾链 %s 对 %s 失败" % (chain, expected),
           math_case(chain, expected)["passed"] is False)
    ok("比较运算符 x<=2 不当作等式链", math_case("x<=2", "2")["passed"] is False)
    ok("相等运算符 x==2 不当作等式链", math_case("x==2", "2")["passed"] is False)
    ok("尾随等号 x=2= 失败", math_case("x=2=", "2")["passed"] is False)
    ok("空实际值失败", math_case("", "2")["passed"] is False)
    ok("纯空白实际值失败", math_case("   ", "2")["passed"] is False)
    ok("None 实际值失败", math_case(None, "2")["passed"] is False)
    ok("非字符串实际值失败", math_case(2, "2")["passed"] is False)
    ok("空期望失败", math_case("x=2", "")["passed"] is False)
    ok("未闭合 boxed 失败", math_case(r"\boxed{x=2", "2")["passed"] is False)
    ok("缺花括号 boxed 失败", math_case(r"\boxed x=2", "2")["passed"] is False)

    print("== 4. 套件集成：math_answer 接入 run_suite ==")
    suite = Suite(
        id="math_answer_integration", version="1.0",
        checks=[CheckSpec(name="answer", type="math_answer",
                          path="resp.text", expect="n(2n+3)")],
        cases=[Case(id="GOOD", input="good"), Case(id="BAD", input="bad"),
               Case(id="CONTRADICTION", input="contradiction")],
        thresholds={"pass_rate": 0.7},
    )

    def backend(question: str, **_: object):
        text = {
            "good": issue,
            "bad": r"\boxed{\dim V=2n^2+3n=n(2n+1)}",
            "contradiction": r"\boxed{\dim V=2=3}",
        }[question]
        return Answer(text=text, decision="ANSWER")

    res = run_suite(suite, backend)
    ok("套件按 math_answer 判出 1 通过 2 失败",
       res.metrics["passed"] == 1 and res.metrics["failed"] == 2,
       str(res.metrics))
    ok("正确链用例通过", res.cases[0]["passed"] is True)
    ok("错目标用例失败在 answer",
       res.cases[1]["passed"] is False
       and any(c["name"] == "answer" and not c["passed"]
               for c in res.cases[1]["checks"]))
    ok("矛盾链用例失败在 answer",
       res.cases[2]["passed"] is False
       and any(c["name"] == "answer" and not c["passed"]
               for c in res.cases[2]["checks"]))

    print(f"smoke_v67: {PASS} checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())