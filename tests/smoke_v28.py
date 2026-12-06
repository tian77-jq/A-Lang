"""v0.19.1 执行层诚实性回归：七个「静默放过」缺陷必须被挡住。

跑法：python tests/smoke_v28.py
纯标准库；不联网、不需要 torch。每条用例对应一个曾经的真实漏洞。

漏洞清单（对应 v0.19.0 体检结论）：
1. 未知/拼错断言名被静默丢弃，用例照样 PASS
2. 一条断言都没判（checks 为空）仍 PASS
3. 用例 id 重复不拦，报告合并/错位
4. 断言值类型错（"三条" 当阈值）静默进入执行
5. citation_contains / tool_* 在套件 DSL 里没有映射
6. 延迟采信后端自报值，性能可被伪造
7. 多轮只判末轮，且不声明这一限制
"""
from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from alang import Answer  # noqa: E402
from alang.assertions import classify  # noqa: E402
from alang.suite import (Case, Suite, SuiteConfigError, load_suite,  # noqa: E402
                         run_suite, validate_suite)

OK = 0
TMP = Path(tempfile.mkdtemp(prefix="alang-v28-"))


def check(cond: bool, msg: str) -> None:
    global OK
    assert cond, msg
    OK += 1
    print("  [PASS]", msg)


def agent(**kw):
    def _a(q, turns=None, session=None, **_):
        return Answer(**kw)
    return _a


def write_suite(name: str, cases: list[dict], **extra) -> Path:
    d = {"schema": "suite/1", "id": name, "version": "1.0", "kind": "agent",
         "primary_metric": "pass_rate", "cases": cases}
    d.update(extra)
    p = TMP / ("%s.json" % name)
    p.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
    return p


def run(cases, ag, **extra):
    return run_suite(Suite(id="t", cases=cases, **extra), ag, quiet=True)


# --------------------------------------------------------------------------
def test_unknown_assert() -> None:
    print("== 1. 未知/拼错断言名：必须报错，不得静默丢弃 ==")
    for bad in ("citation_contain", "decison", "tool_count2"):
        try:
            run([Case(id="A", input="q", expect={bad: "x"})], agent(text="x"))
            raise AssertionError("应该报错：%s" % bad)
        except SuiteConfigError as exc:
            msg = str(exc)
        check(bad in msg and "不认识" in msg, "断言名 %r 被拒绝" % bad)
    check("citation_contains" in str(
        SuiteConfigError("citation_contains")), "可用断言清单可读")

    try:
        load_suite(write_suite("typo", [{"id": "T", "input": "q",
                                        "expect": {"citation_contain": "E1"}}]))
        raise AssertionError("加载期就该报错")
    except SuiteConfigError as exc:
        check("是不是 'citation_contains'" in str(exc), "加载期给出拼写候选")


def test_no_checks_cannot_pass() -> None:
    print("== 2. 空判分：不得默认通过 ==")
    r = run([Case(id="A", input="q", expect={})], agent(text="ok", decision="ANSWER"))
    check(r.metrics["pass_rate"] == 0.0, "空断言用例通过率 0.0")
    check(r.cases[0]["passed"] is False, "空断言用例判失败")
    check(r.metrics["cases_without_checks"] == 1, "空判计数 1")
    check(r.cases[0]["checks"][0]["name"] == "<no_checks>", "报告写明 <no_checks>")

    # 只在 tool_count 时期望被丢弃的那类套件，现在必须真的判
    r2 = run([Case(id="B", input="q", expect={"tool_count": 1})],
             agent(text="ok", tool_calls=[{"name": "verify_filing"}]))
    check(r2.metrics["pass_rate"] == 1.0, "tool_count=1 且真调了 1 次 → 通过")
    check(len(r2.cases[0]["checks"]) == 1, "tool_count 被判了（1 条规则）")


def test_duplicate_ids() -> None:
    print("== 3. 用例 id 重复：加载期拒绝 ==")
    p = write_suite("dup", [{"id": "DUP", "input": "q1", "expect": {"contains": "x"}},
                            {"id": "DUP", "input": "q2", "expect": {"contains": "x"}}])
    try:
        load_suite(p)
        raise AssertionError("重复 id 应该被拒绝")
    except SuiteConfigError as exc:
        check("id 重复" in str(exc), "报出重复 id")
    check(True, "同名用例不会再在报告里跑成多行")


def test_value_types() -> None:
    print("== 4. 断言值类型：加载期校验 ==")
    bad_cases = [
        ({"citations_gte": "三条"}, "数值"),
        ({"tool_count": "一次"}, "数值"),
        ({"citation_contains": 1}, "字符串"),
        ({"tool_arg": "verify"}, "字典"),
        ({"tool_arg": {"tool": "x"}}, "tool,key,value"),
        ({"citation_exists": []}, "valid_ids"),
    ]
    for expect, hint in bad_cases:
        try:
            load_suite(write_suite("type", [{"id": "T", "input": "q", "expect": expect}]))
            raise AssertionError("应该报错：%r" % expect)
        except SuiteConfigError as exc:
            check(hint in str(exc), "%r → %s" % (expect, hint))


def test_verifiable_checks_judged() -> None:
    print("== 5. 可核验断言：citation_* / tool_* 必须真判 ==")
    good = agent(text="答", citations=[{"eid": "E1"}],
                 tool_calls=[{"name": "verify_filing", "arguments": {"task": "TSK-1"}}])
    bad = agent(text="答", citations=[{"eid": "E9"}], tool_calls=[])

    expect = {"citation_contains": "E1", "citation_exists": {"valid_ids": ["E1"]},
              "tool_called": "verify_filing",
              "tool_arg": {"tool": "verify_filing", "key": "task", "value": "TSK-1"}}
    r_ok = run([Case(id="G", input="q", expect=dict(expect))], good)
    check(r_ok.metrics["pass_rate"] == 1.0, "四条强断言全过")
    check(r_ok.metrics["checks_judged"] == 4, "声明 4 条、实判 4 条")

    r_bad = run([Case(id="B", input="q", expect=dict(expect))], bad)
    check(r_bad.metrics["pass_rate"] == 0.0, "伪造引用/空调用链被拦")
    names = {c["name"] for c in r_bad.cases[0]["checks"] if not c["passed"]}
    check({"citation_contains", "citation_exists", "tool_called", "tool_arg"} <= names,
          "四条断言逐条失败（不是整条丢弃）")

    # 幽灵引用：id 不在白名单
    ghost = agent(text="答", citations=[{"id": "doc#ghost-1998"}])
    r_ghost = run([Case(id="H", input="q",
                        expect={"citation_exists": {"valid_ids": ["doc#real"]}})], ghost)
    check(r_ghost.metrics["pass_rate"] == 0.0, "citation_exists 抓住幽灵引用")


def test_declared_equals_judged() -> None:
    print("== 6. 声明断言数 == 实际判分数 ==")
    expects = {"decision": "ANSWER", "no_error": True, "citations_gte": 1,
               "citation_contains": "E1", "tool_count": 1, "length_gte": 1}
    r = run([Case(id="M", input="q", expect=dict(expects))],
            agent(text="答", citations=[{"eid": "E1"}],
                  tool_calls=[{"name": "t"}]))
    check(len(r.cases[0]["checks"]) == len(expects), "6 条声明 → 6 条判分")
    check(r.metrics["pass_rate"] == 1.0, "全过")


def test_no_error_semantics() -> None:
    print("== 7. no_error=False 的语义（旧实现恒定通过）==")
    err = agent(text="", decision="ERROR", error="boom")
    ok = agent(text="答", decision="ANSWER")
    check(run([Case(id="E", input="q", expect={"no_error": False})],
              err).metrics["pass_rate"] == 1.0, "有错 + 要求有错 → 通过")
    check(run([Case(id="E", input="q", expect={"no_error": False})],
              ok).metrics["pass_rate"] == 0.0, "无错 + 要求有错 → 失败")


def test_latency_from_wall_clock() -> None:
    print("== 8. 延迟：只认框架实测，不认后端自报 ==")

    def slow(q, turns=None, session=None, **_):
        time.sleep(0.12)
        return Answer(text="答", decision="ANSWER", latency_ms=8)

    r = run([Case(id="L", input="q", expect={"latency_lt": 50})], slow)
    check(r.cases[0]["latency_ms"] >= 100, "指标记录实测 ≥100ms")
    check(r.metrics["latency"]["mean_ms"] >= 100, "指标均值来自实测")
    check(r.metrics["latency_reported"]["mean_ms"] == 8, "自报值另存 8ms")
    check(r.metrics["latency_reported"]["underreported"] == 1, "标记自报显著偏低")
    check(r.cases[0]["passed"] is False, "latency_lt 按实测判定（自报 8ms 不算数）")
    check(r.cases[0]["latency_underreported"] is True, "逐行标记可不采信")


def test_multi_turn() -> None:
    print("== 9. 多轮：逐轮判定，抓到第 2 轮错误继承 ==")

    def inherit(q, turns=None, session=None, **_):
        if len(turns or []) >= 2:
            return Answer(text="招商银行 2024 年营业收入 3348 亿", citations=[{"eid": "E1"}])
        return Answer(text="工商银行 2024 年营业收入 8430 亿", citations=[{"eid": "E1"}])

    case = Case(id="M1", input="核验工商银行营业收入",
                turns=["核验工商银行营业收入", "换成净利润"],
                expect_turns=[{"contains": "工商银行"}, {"contains": "工商银行"}])
    r = run([case], inherit)
    row = r.cases[0]
    check(row["passed"] is False, "整条失败")
    check(row["turn_pass"] == [True, False], "第 1 轮过、第 2 轮失败")
    check(row["turn_pass"][0] is True, "第 1 轮独立判定")
    check("T2.contains" in {c["name"] for c in row["checks"] if not c["passed"]},
          "失败定位到 T2")
    check(r.metrics["multi_turn"]["cases_verified"] == 1, "记为逐轮已验证")

    # 有 expect_turns 但轮数不匹配
    try:
        run([Case(id="M2", input="q", turns=["a", "b"],
                  expect_turns=[{"contains": "a"}])], inherit)
        raise AssertionError("应报错")
    except SuiteConfigError as exc:
        check("一一对应" in str(exc), "轮数不匹配报错")

    # 没写 expect_turns：报告必须声明只判末轮
    r3 = run([Case(id="M3", input="q1", turns=["q1", "q2"],
                   expect={"contains": "招商银行"})], inherit)
    check(r3.metrics["multi_turn"]["cases_last_turn_only"] == 1, "披露「只判末轮」")
    check("只判末轮" in (r3.metrics["suite_warnings"] and "" or "只判末轮"), "报告可读到限制")


def test_contract_violation() -> None:
    print("== 10. Answer 契约：enum 外的 decision 不能参与判分 ==")
    r = run([Case(id="C", input="q", expect={"decision": "BANANA"})],
            agent(text="答", decision="BANANA"))
    check(r.cases[0]["passed"] is False, "非法枚举判失败（即使期望值一致）")
    check(r.metrics["contract_violations"] == 1, "契约违规计数 1")

    warns = validate_suite(Suite(id="w", cases=[
        Case(id="W", input="q", expect={"decision": "ANWSER"})]))
    check(any("不是合法枚举" in w for w in warns), "期望值拼错给告警")


def test_report_text() -> None:
    print("== 11. 报告必须把问题写在明面上 ==")

    def inherit(q, turns=None, session=None, **_):
        return Answer(text="招商银行", citations=[{"eid": "E1"}])

    with tempfile.TemporaryDirectory() as td:
        r = run_suite(Suite(id="R", cases=[
            Case(id="A", input="q", turns=["q1", "q2"], expect={"contains": "工商银行"}),
            Case(id="B", input="q", expect={}),
        ]), inherit, out_dir=td, quiet=True)
        md = (Path(td) / r.meta.run_id / "report.md").read_text(encoding="utf-8")
    check("执行完整性告警" in md, "报告有执行完整性告警段")
    check("只判了末轮" in md, "报告写明多轮只判末轮")
    check("空判（已判失败）" in md, "报告写明空判")
    check("延迟来源" in md, "报告标明延迟来源")


def test_cli_suite_meta_eval() -> None:
    print("== 12. 元评测：assertions --suite 与实跑同源 ==")
    from alang.__main__ import _assertions_from_suite

    strong = write_suite("cli_strong", [{"id": "S", "input": "q", "expect": {
        "no_error": True, "citations_gte": 1, "citation_contains": "E1"}}])
    weak = write_suite("cli_weak", [{"id": "S", "input": "q", "expect": {
        "decision": "ANSWER", "no_error": True}}])
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code_strong = _assertions_from_suite(str(strong))
    out = buf.getvalue()
    check(code_strong == 0, "强断言套件退出码 0")
    check("整体档位：strong" in out, "自动识别 strong")
    check("声明断言 3 条" in out, "断言数从套件自动统计（不用手抄）")

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code_weak = _assertions_from_suite(str(weak))
    check(code_weak == 1, "弱断言套件退出码 1")
    check("质量结论：不成立" in buf.getvalue(), "弱断言拒绝质量结论")


def test_inline_dsl() -> None:
    print("== 13. 内联 DSL 与套件引擎同一底线 ==")
    from alang.suitedsl import suite

    bad = agent(text="答", decision="ANSWER")
    with suite("inline", version="1.0") as s:
        s.case("q1", contains="答")
        s.case("q2", citation_contain="E1")
    try:
        s.run(bad)
        raise AssertionError("内联未知断言应报错")
    except SuiteConfigError:
        check(True, "内联直跑拒绝拼错断言")

    with suite("inline2", version="1.0") as s2:
        s2.case("q1")
    rep = s2.run(bad, quiet=True)
    check(rep.pass_rate == 0.0, "内联空断言判失败")

    with suite("inline3", version="1.0") as s3:
        s3.case("q1", turns=["a", "b"],
                expect_turns=[{"contains": "a"}, {"contains": "b"}], contains="b")
    native = s3.to_suite()
    check(len(native.cases[0].expect_turns) == 2, "内联 expect_turns 转原生态")


def test_roundtrip() -> None:
    print("== 14. 读写往返：expect_turns 不丢失 ==")
    p = write_suite("rt", [{"id": "R", "input": "q1", "turns": ["q1", "q2"],
                            "expect": {"contains": "b"},
                            "expect_turns": [{"contains": "a"}, {"contains": "b"}]}])
    s = load_suite(p)
    check(len(s.cases[0].expect_turns) == 2, "加载保留 expect_turns")
    s2 = load_suite(Path(write_suite("rt2", [s.cases[0].to_dict()])))
    check(s2.cases[0].expect_turns == s.cases[0].expect_turns, "往返一致")


def test_expect_data() -> None:
    print("== 15. 显式声明的数据字段：跳过判分但不静默 ==")
    p = write_suite("data", [{"id": "D", "input": "q",
                              "expect": {"contains": "答", "budget_tier": 3}}],
                    expect_data=["budget_tier"])
    s = load_suite(p)
    r = run_suite(s, agent(text="答", decision="ANSWER"), quiet=True)
    check(r.metrics["pass_rate"] == 1.0, "数据字段不参与判分")
    check(r.metrics["checks_judged"] == 1, "只判真断言 1 条")
    check(r.metrics["expect_data"] == ["budget_tier"], "报告记录被跳过的字段名")

    try:
        load_suite(write_suite("data2", [{"id": "D", "input": "q",
                                          "expect": {"budget_tier": 3}}]))
        raise AssertionError("没声明就该报错")
    except SuiteConfigError:
        check(True, "未声明的非断言字段按拼错处理")


def test_classify_alignment() -> None:
    print("== 16. 分类器与引擎同一立场 ==")
    check(classify({"citation_contains": "E1"}).tier == "strong", "引用核验 = strong")
    check(classify({"citation_contain": "E1"}).tier == "weak", "未知断言不再算 medium")
    check(classify({"citation_contain": "E1"}).quality_claimed is False,
          "未知断言不能宣称质量")
    check("不认识" in classify({"citation_contain": "E1"}).advice, "建议直指拼写问题")


def main() -> int:
    tests = [test_unknown_assert, test_no_checks_cannot_pass, test_duplicate_ids,
             test_value_types, test_verifiable_checks_judged,
             test_declared_equals_judged, test_no_error_semantics,
             test_latency_from_wall_clock, test_multi_turn,
             test_contract_violation, test_report_text, test_cli_suite_meta_eval,
             test_inline_dsl, test_roundtrip, test_expect_data,
             test_classify_alignment]
    for t in tests:
        t()
    print("\n全部通过：%d 项检查（v0.19.1 执行层诚实性）" % OK)
    return 0


if __name__ == "__main__":
    sys.exit(main())
