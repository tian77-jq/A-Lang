"""smoke_v66 —— suite `sequence` 有序子序列判分（用于多步 agent 事件/消息顺序回归）。

来源：Mastra #34574（signal 到达后 Step 1 回复被排到 signal 之后）复盘。
套件经常只需要断言「这些事件按这个先后出现」，而不是整段 JSON 完全相等；
`sequence` 在非空列表里按顺序匹配期望项，允许夹杂其他事件；缺失、空列表、
空期望、字符串/标量一律 fail-closed，避免空结果误过。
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


def seq_case(actual, wanted, **kwargs):
    spec = CheckSpec(name="order", type="sequence", path="resp.observed.order",
                     expect=wanted, **kwargs)
    return judge(spec, {"resp": {"observed": {"order": actual}}})


def main() -> int:
    print("== 1. sequence 正例：有序子序列/重复项/对象 ==")
    r = seq_case(["u1", "a1", "s1"], ["u1", "a1", "s1"])
    ok("完全相同序列通过", r["passed"] is True, str(r))
    r = seq_case(["u1", "debug", "a1", "noise", "s1", "tail"], ["u1", "a1", "s1"])
    ok("允许夹杂其他事件的有序子序列通过", r["passed"] is True, str(r))
    r = seq_case(["a", "b", "a", "c"], ["a", "a"])
    ok("重复项按顺序消费通过", r["passed"] is True, str(r))
    r = seq_case(["start", {"role": "assistant", "id": "a1"}, {"role": "signal", "id": "s1"}],
                 [{"role": "assistant", "id": "a1"}, {"role": "signal", "id": "s1"}])
    ok("dict 元素按值相等匹配通过", r["passed"] is True, str(r))
    spec = CheckSpec(name="tuple_ok", type="sequence", path="resp.observed.order",
                     expect=("b", "c"))
    r = judge(spec, {"resp": {"observed": {"order": ("a", "b", "c")}}})
    ok("tuple 实际值/期望值通过", r["passed"] is True, str(r))

    print("== 2. sequence 反例：顺序错误/缺项/重复次数不足 ==")
    ok("顺序颠倒失败", seq_case(["u1", "s1", "a1"], ["u1", "a1", "s1"])["passed"] is False)
    ok("缺期望项失败", seq_case(["u1", "a1"], ["u1", "a1", "s1"])["passed"] is False)
    ok("重复次数不足失败", seq_case(["a", "b"], ["a", "a"])["passed"] is False)
    ok("期望项顺序在尾部颠倒失败", seq_case(["a", "b", "c"], ["a", "c", "b"])["passed"] is False)

    print("== 3. fail-closed：空/缺失/非列表均不得通过 ==")
    ok("空列表失败", seq_case([], [])["passed"] is False)
    ok("空期望失败", seq_case(["a"], [])["passed"] is False)
    ok("None 实际失败", seq_case(None, ["a"])["passed"] is False)
    ok("字符串实际值失败（不把字符当事件）", seq_case("abc", ["a"])["passed"] is False)
    ok("标量期望失败", seq_case(["a", "b"], "a")["passed"] is False)
    r = judge(CheckSpec(name="missing", type="sequence", path="resp.observed.nope",
                        expect=["a"]), {"resp": {"observed": {}}})
    ok("路径缺失失败", r["passed"] is False and r["actual"] == "<缺失>", str(r))
    r = judge(CheckSpec(name="missing_skip", type="sequence", path="resp.observed.nope",
                        expect=["a"], skip_if_missing=True), {"resp": {"observed": {}}})
    ok("skip_if_missing=True 时跳过且不计失败", r["passed"] is True and r["skipped"] is True)

    print("== 4. 套件集成：sequence 判定接入 run_suite ==")
    suite = Suite(
        id="seq_integration", version="1.0",
        checks=[CheckSpec(name="turn_order", type="sequence",
                          path="resp.observed.order", expect=["u1", "a1", "s1"])],
        cases=[Case(id="GOOD", input="good"), Case(id="BAD", input="bad")],
        thresholds={"pass_rate": 0.5},
    )

    def backend(question: str, **_: object):
        order = (["u1", "noise", "a1", "s1"] if question == "good"
                 else ["u1", "s1", "a1"])
        return Answer(text="ok" if question == "good" else "wrong order",
                      decision="ANSWER", raw={"observed": {"order": order}})

    res = run_suite(suite, backend)
    ok("套件按 sequence 判出 1 通过 1 失败",
       res.metrics["passed"] == 1 and res.metrics["failed"] == 1,
       str(res.metrics))
    ok("正确顺序用例通过", res.cases[0]["passed"] is True)
    ok("错误顺序用例失败在 turn_order",
       res.cases[1]["passed"] is False
       and any(c["name"] == "turn_order" and not c["passed"]
               for c in res.cases[1]["checks"]))

    print(f"smoke_v66: {PASS} checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())