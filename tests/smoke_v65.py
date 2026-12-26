"""smoke_v65 —— 负向断言 fail-closed：空回答/执行失败不能拿满分。

背景：Mastra #34577 里数据集实验目标执行失败后仍用空输出跑 scorer，
`checks.excludes("cannot")` 对空输出返回 1 分；A-Lang 自己的
`not_contains` 在 `Answer.text is None` / 空串时也会把「没答」判成
「答了且不含禁词」，后端抛异常变成 `decision=ERROR` 时只看断言也可能
被负向断言混过去。本 smoke 验证：
1) `not_contains` 对 None、空串、纯空白、空容器一律失败（fail-closed）；
2) 正常非空正文且不含禁词仍通过，且含禁词照常失败；
3) suite 里 `resp.text` 的 not_contains 同样 fail-closed，不因空文本通过；
4) 后端抛异常 / 返回 ERROR / 带 error 时，普通断言（包括只有负向断言）
   都会追加 `<execution_error>` 失败项，failure.kind 仍为 backend_error；
5) 显式测试错误契约（no_error=False、decision=ERROR、error=...）不受影响，
   保留 smoke_v28 既有语义。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from alang.agent import Answer, _op_not_contains, verify_answer  # noqa: E402
from alang.suite import Case, CheckSpec, Suite, _cmp_not_contains, run_suite  # noqa: E402

PASS = 0


def ok(name: str, cond: bool, detail: str = "") -> None:
    global PASS
    assert cond, "%s 失败 %s" % (name, detail)
    PASS += 1
    print("[OK] " + name)


def names(case: dict) -> list[str]:
    return [c["name"] for c in case.get("checks") or []]


def main() -> int:
    print("== 1. verify_answer / _op_not_contains fail-closed ==")
    ok("_op_not_contains(None) 失败", _op_not_contains(None, "bad")[0] is False)
    ok("_op_not_contains 空串失败", _op_not_contains("", "bad")[0] is False)
    ok("_op_not_contains 纯空白失败", _op_not_contains("  \n\t", "bad")[0] is False)
    ok("_op_not_contains 空列表失败", _op_not_contains([], "bad")[0] is False)
    ok("_op_not_contains 非空正文且不含禁词通过",
       _op_not_contains("这是正常回答", "bad")[0] is True)
    ok("_op_not_contains 含禁词仍失败",
       _op_not_contains("cannot answer", "cannot")[0] is False)
    ok("_op_not_contains 数字 0 视为非空实际值",
       _op_not_contains(0, "bad")[0] is True)

    v_empty = verify_answer(Answer(text="", decision="ANSWER"), {"not_contains": "cannot"})
    ok("verify_answer 空文本 not_contains 失败", v_empty["passed"] is False)
    ok("失败明细说明空/缺失，而不是假装通过",
       "为空" in (v_empty["checks"][0].get("detail") or ""))
    v_none = verify_answer(Answer(text=None, decision="ANSWER"), {"not_contains": "cannot"})
    ok("verify_answer None 文本 not_contains 失败", v_none["passed"] is False)
    v_clean = verify_answer(Answer(text="正常答复", decision="ANSWER"), {"not_contains": "cannot"})
    ok("verify_answer 非空且不含禁词通过", v_clean["passed"] is True)

    print("== 2. suite 比较器 fail-closed ==")
    spec = CheckSpec(name="no_bad", type="not_contains", path="resp.text", expect="cannot")
    ok("_cmp_not_contains(None) 失败", _cmp_not_contains(spec, None) is False)
    ok("_cmp_not_contains 空串失败", _cmp_not_contains(spec, "") is False)
    ok("_cmp_not_contains 空白失败", _cmp_not_contains(spec, "   ") is False)
    ok("_cmp_not_contains 空 dict 失败", _cmp_not_contains(spec, {}) is False)
    ok("_cmp_not_contains 非空干净文本通过", _cmp_not_contains(spec, "clean answer") is True)
    ok("_cmp_not_contains 含禁词失败", _cmp_not_contains(spec, "cannot") is False)
    ok("_cmp_not_contains 非空整数通过", _cmp_not_contains(spec, 0) is True)

    print("== 3. suite 运行：空回答不能靠负向断言通过 ==")
    s_neg = Suite(
        id="neg_only", version="1.0",
        checks=[CheckSpec(name="no_forbidden", type="not_contains",
                          path="resp.text", expect="cannot")],
        cases=[Case(id="EMPTY", input="q"), Case(id="CLEAN", input="q")],
        thresholds={"pass_rate": 1.0},
    )

    def ans_agent(text, decision="ANSWER", error=None):
        def agent(question, turns=None):
            return Answer(text=text, decision=decision, error=error)
        return agent

    r_empty = run_suite(s_neg, ans_agent(""))
    ok("空文本套件整体 0% 通过", r_empty.metrics["pass_rate"] == 0.0,
       str(r_empty.metrics["pass_rate"]))
    ok("空文本用例失败在 no_forbidden", r_empty.cases[0]["passed"] is False
       and "no_forbidden" in names(r_empty.cases[0]), str(names(r_empty.cases[0])))
    r_clean = run_suite(s_neg, ans_agent("clean answer"))
    ok("干净非空回答套件 100% 通过", r_clean.metrics["pass_rate"] == 1.0)

    print("== 4. 后端异常 / ERROR 不能混过普通断言 ==")
    s_boom = Suite(
        id="boom_neg", version="1.0",
        checks=[CheckSpec(name="no_forbidden", type="not_contains",
                          path="resp.text", expect="cannot")],
        cases=[Case(id="BOOM", input="q")],
    )

    def boom(question, turns=None):
        raise RuntimeError("backend exploded")

    rb = run_suite(s_boom, boom)
    cb = rb.cases[0]
    fb = cb.get("failure") or {}
    ok("后端抛异常时只有负向断言也判失败",
       cb["passed"] is False and rb.metrics["pass_rate"] == 0.0)
    ok("后端异常追加 <execution_error> 失败项",
       "<execution_error>" in names(cb), str(names(cb)))
    ok("后端异常仍归类 backend_error",
       fb.get("kind") == "backend_error" and fb.get("failed_checks"),
       str(fb))
    ok("后端异常失败模式含 execution_error",
       "execution_error" in (fb.get("pattern") or ""), str(fb.get("pattern")))

    r_err = run_suite(s_neg, ans_agent("clean", decision="ERROR", error="down"))
    ok("返回 Answer(ERROR, error=...) 时负向断言套件也失败",
       r_err.cases[0]["passed"] is False
       and "<execution_error>" in names(r_err.cases[0]), str(names(r_err.cases[0])))
    r_err2 = run_suite(s_neg, ans_agent("clean", decision="ERROR", error=None))
    ok("仅 decision=ERROR 无 error 字段也判失败",
       r_err2.cases[0]["passed"] is False
       and "<execution_error>" in names(r_err2.cases[0]), str(names(r_err2.cases[0])))
    r_err3 = run_suite(s_neg, ans_agent("clean", decision="ANSWER", error="upstream died"))
    ok("decision=ANSWER 但带 error 也判失败",
       r_err3.cases[0]["passed"] is False
       and "<execution_error>" in names(r_err3.cases[0]), str(names(r_err3.cases[0])))

    print("== 5. 显式错误契约保持兼容 ==")
    s_noerr = Suite(
        id="noerr", version="1.0",
        cases=[Case(id="E", input="q", expect={"no_error": False})],
    )
    r_noerr = run_suite(s_noerr, ans_agent("", decision="ERROR", error="boom"))
    ok("no_error=False 仍允许 ERROR（smoke_v28 兼容）",
       r_noerr.cases[0]["passed"] is True
       and "<execution_error>" not in names(r_noerr.cases[0]),
       str(names(r_noerr.cases[0])))
    s_dec = Suite(
        id="decerr", version="1.0",
        cases=[Case(id="E", input="q", expect={"decision": "ERROR", "not_contains": "bad"})],
    )
    r_dec = run_suite(s_dec, ans_agent("clean", decision="ERROR", error="boom"))
    ok("显式 decision=ERROR 的断言仍可通过",
       r_dec.cases[0]["passed"] is True
       and "<execution_error>" not in names(r_dec.cases[0]),
       str(names(r_dec.cases[0])))
    s_strict = Suite(
        id="strict", version="1.0",
        cases=[Case(id="E", input="q", expect={"no_error": True, "not_contains": "bad"})],
    )
    r_strict = run_suite(s_strict, ans_agent("clean", decision="ERROR", error="boom"))
    ok("要求 no_error=True 时 ERROR 失败",
       r_strict.cases[0]["passed"] is False
       and "<execution_error>" in names(r_strict.cases[0]))

    print(f"smoke_v65: {PASS} checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
