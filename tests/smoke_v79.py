"""smoke_v79 —— suite 新增 `symbol_answer`：纯符号答案按有序整串判对。

来源：UKGovernmentBEIS/inspect_ai #7667（exact()/f1() 对 BBH dyck_languages 的
纯括号答案 `] ]` 等一律判 0，因为 _remove_punc 把标点全部删掉后只剩空串）。
A-Lang 的判分器此前没有纯符号答案的比较类型，这里补上：

- 空白折叠（trim + 连续空白归一）后，整串符号相等才算对；
- 顺序、个数、符号之间的空白位置都算数：`) }` != `} )`、`] ]` != `]]`、`+` != `-`；
- 空串 / 纯空白 / 含字母数字的答案或期望值 / 非字符串一律 fail-closed。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from alang.agent import Answer  # noqa: E402
from alang.suite import (  # noqa: E402
    _CHECK_TYPES,
    _COMPARATORS,
    Case,
    CheckSpec,
    Suite,
    judge,
    run_suite,
)

PASS = 0


def ok(name: str, cond: bool, detail: str = "") -> None:
    global PASS
    assert cond, "%s 失败 %s" % (name, detail)
    PASS += 1
    print("[OK] " + name)


def sym_case(actual, expected):
    spec = CheckSpec(name="ans", type="symbol_answer", path="resp.text",
                     expect=expected)
    return judge(spec, {"resp": {"text": actual}})


def main() -> int:
    print("== 1. 类型已注册 ==")
    ok("symbol_answer 在 _CHECK_TYPES", "symbol_answer" in _CHECK_TYPES)
    ok("symbol_answer 在 _COMPARATORS", "symbol_answer" in _COMPARATORS)

    print("== 2. dyck_languages 式纯括号答案判对（issue 原表） ==")
    for actual, expected in [
        ("] ]", "] ]"), ("] ] ]", "] ] ]"), ("[ ]", "[ ]"),
        ("[ [ ] ]", "[ [ ] ]"), ("[ ] ) {", "[ ] ) {"), (") }", ") }"),
        ("{ ( [ ] ) }", "{ ( [ ] ) }"), ("]]", "]]"),
    ]:
        ok("%r 对 %r 通过" % (actual, expected),
           sym_case(actual, expected)["passed"] is True)

    print("== 3. 其他纯符号答案：运算符、标点、单字符 ==")
    for actual, expected in [
        ("<=", "<="), (">=", ">="), ("!=", "!="), ("==", "=="),
        ("&&", "&&"), ("||", "||"), ("+", "+"), ("*", "*"),
        ("%", "%"), ("$", "$"), ("-", "-"), ("->", "->"), ("[]", "[]"),
        ("?", "?"), ("...", "..."), ("(", "("), ("!!", "!!"),
    ]:
        ok("%r 对 %r 通过" % (actual, expected),
           sym_case(actual, expected)["passed"] is True)

    print("== 4. 空白折叠：首尾空白与连续空白归一 ==")
    for actual, expected in [
        ("  ] ]  ", "] ]"), ("] ]", "  ] ]"), ("]  ]", "] ]"),
        ("[  ]", "[ ]"), ("\n] \n\t]\n", "] ]"), (" < = ", "< ="),
    ]:
        ok("%r 对 %r 通过" % (actual, expected),
           sym_case(actual, expected)["passed"] is True)

    print("== 5. 顺序、个数、间距敏感：不同序列一律判错 ==")
    for actual, expected in [
        (") }", "} )"), ("[ ]", "] ["), ("( )", ") ("), ("+ -", "- +"),
        ("!=", "=!"), ("<>", "><"), (") }", ")}"), ("]]", "]]]"),
        ("+", "-"), ("<=", ">="), ("&&", "||"), ("] ]", "]" ),
    ]:
        ok("%r 对 %r 失败" % (actual, expected),
           sym_case(actual, expected)["passed"] is False)

    print("== 6. 空白 / 字母数字 / 非字符串 fail-closed ==")
    for actual, expected in [
        ("", "] ]"), ("   ", "] ]"), ("\t\n", "] ]"),
        ("] ]", ""), ("] ]", "   "), ("", "-"), ("", ""),
        ("] ]", "blue"), ("blue", "] ]"), ("-", "A"), ("A", "-"),
        ("<<", "<<1"), ("blue", "blue"), ("hello world", "hello"),
    ]:
        ok("%r 对 %r 失败" % (actual, expected),
           sym_case(actual, expected)["passed"] is False)
    for actual, expected in [(None, "] ]"), (123, "123"), (["] ]"], "] ]")]:
        ok("非法实际值 %r 失败" % (actual,),
           sym_case(actual, expected)["passed"] is False)
    for expected in [None, 123, ["] ]"], "blue", ""]:
        ok("非法期望值 %r 失败" % (expected,),
           sym_case("] ]", expected)["passed"] is False)

    print("== 7. 既有判分类型控制组不受影响 ==")
    ctrl_num = CheckSpec(name="n", type="numeric_answer", path="resp.text",
                         expect="775000")
    ok("numeric_answer ₹7,75,000 仍通过",
       judge(ctrl_num, {"resp": {"text": "₹7,75,000"}})["passed"] is True)
    ctrl_eq = CheckSpec(name="t", type="equals", path="resp.text",
                        expect="hello")
    ok("equals hello 仍通过",
       judge(ctrl_eq, {"resp": {"text": "hello"}})["passed"] is True)
    ok("equals 不把符号答案当相等",
       judge(ctrl_eq, {"resp": {"text": "] ]"}})["passed"] is False)

    print("== 8. 套件集成：symbol_answer 接入 run_suite ==")
    suite = Suite(
        id="symbol_answer_only", version="1.0",
        checks=[CheckSpec(name="answer", type="symbol_answer",
                          path="resp.text", expect="] ]")],
        cases=[Case(id="DYCK_MATCH", input="match"),
               Case(id="DYCK_EXTRA", input="extra"),
               Case(id="DYCK_BLANK", input="blank"),
               Case(id="DYCK_WORD", input="word")],
        thresholds={"pass_rate": 0.5},
    )

    def backend(question: str, **_: object):
        text = {
            "match": "  ] ] ",
            "extra": "] ] ]",
            "blank": "",
            "word": "blue",
        }[question]
        return Answer(text=text, decision="ANSWER")

    res = run_suite(suite, backend)
    ok("套件判出 1 通过 3 失败",
       res.metrics["passed"] == 1 and res.metrics["failed"] == 3,
       str(res.metrics))
    ok("空白包裹的 ] ] 用例通过", res.cases[0]["passed"] is True)
    ok("非预期文本用例失败", res.cases[1]["passed"] is False)
    ok("空答案用例失败", res.cases[2]["passed"] is False)
    ok("普通单词用例失败", res.cases[3]["passed"] is False)

    print(f"smoke_v79: {PASS} checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
